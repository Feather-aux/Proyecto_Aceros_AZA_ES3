"""Política de acceso configurable (RNF-01 · retroalimentación de Robotic Systems).

Robotic Systems pidió que el límite de intentos fallidos y la expiración de la sesión no
estuvieran fijos en el código. Estas pruebas cubren:
- las variables de entorno SESION_MINUTOS, ACCESO_MAX_INTENTOS y ACCESO_MINUTOS_BLOQUEO;
- la política global que edita el Administrador;
- la excepción por cuenta, que manda sobre la global;
- las restricciones CHECK de la base y la auditoría de cada cambio.
El paso del tiempo se simula pasando `ahora` a `autenticar()`, como en test_usuarios_acceso.py.
"""

from datetime import UTC, datetime, timedelta

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.db import IntegrityError
from django.test import override_settings

from auditoria.models import EventoAuditoria
from tests.test_seguridad import configuracion
from usuarios import gestion
from usuarios.models import PoliticaAcceso, Rol, Usuario
from usuarios.servicios import autenticar, politica_de

pytestmark = pytest.mark.django_db

CLAVE = "Zx9qLm2vTb"
AHORA = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
GLOBAL = "/usuarios/politica-acceso/"
IP_POR_DEFECTO = {"captcha_tras": 5, "max_intentos_ip": 20, "ventana_ip_minutos": 15}  # Robotic Systems


def crear(email, rol=Rol.OPERADOR):
    return Usuario.objects.create_user(email, CLAVE, nombre_completo=email.split("@")[0].title(),
                                       rol=Rol.objects.get(nombre=rol))


def fallar(usuario, veces):
    """Hace `veces` intentos con contraseña incorrecta y devuelve el último resultado."""
    resultado = None
    for _ in range(veces):
        resultado = autenticar(usuario.email, "incorrecta", ahora=AHORA)
    return resultado


def url_cuenta(usuario):
    return f"/usuarios/{usuario.pk}/acceso/"


@pytest.fixture
def admin():
    return crear("admin@aza.cl", Rol.ADMINISTRADOR)


@pytest.fixture
def cliente_admin(client, admin):
    client.force_login(admin)
    return client


@pytest.fixture
def ana():
    return crear("ana@aza.cl")


# ---------- Variables de entorno (settings.py) ----------

def test_la_expiracion_de_sesion_se_define_en_minutos_por_variable(monkeypatch):
    conf = configuracion(monkeypatch, SESION_MINUTOS="45")
    assert conf["SESSION_COOKIE_AGE"] == 45 * 60


def test_sin_variable_la_sesion_expira_a_los_30_minutos(monkeypatch):
    monkeypatch.delenv("SESION_MINUTOS", raising=False)
    assert configuracion(monkeypatch)["SESSION_COOKIE_AGE"] == 30 * 60


@pytest.mark.parametrize("nombre, valor", [
    ("SESION_MINUTOS", "1"),            # bajo el mínimo (5)
    ("ACCESO_MAX_INTENTOS", "50"),      # sobre el máximo (10)
    ("ACCESO_MINUTOS_BLOQUEO", "cinco"),  # no es un número
])
def test_un_valor_invalido_detiene_el_arranque(monkeypatch, nombre, valor):
    with pytest.raises(ImproperlyConfigured, match=nombre):
        configuracion(monkeypatch, **{nombre: valor})


@override_settings(ACCESO_MAX_INTENTOS=7, ACCESO_MINUTOS_BLOQUEO=20)
def test_la_politica_global_parte_con_los_valores_del_entorno():
    politica = PoliticaAcceso.vigente()
    assert (politica.max_intentos_fallidos, politica.minutos_bloqueo) == (7, 20)


# ---------- Política global (la edita el Administrador) ----------

def test_la_politica_global_cambia_cuantos_intentos_bloquean(admin, ana):
    gestion.actualizar_politica_global(3, 30, por=admin)

    assert not fallar(ana, 2).bloqueado
    resultado = fallar(ana, 1)
    ana.refresh_from_db()

    assert resultado.bloqueado
    assert ana.bloqueado_hasta == AHORA + timedelta(minutes=30)


def test_el_cambio_global_no_altera_un_bloqueo_ya_vigente(admin, ana):
    fallar(ana, 5)  # bloqueada con la política inicial: 15 minutos
    ana.refresh_from_db()
    termino = ana.bloqueado_hasta

    gestion.actualizar_politica_global(5, 60, por=admin)
    ana.refresh_from_db()

    assert ana.bloqueado_hasta == termino


def test_el_cambio_global_queda_en_la_auditoria(admin):
    gestion.actualizar_politica_global(4, 15, por=admin)

    evento = EventoAuditoria.objects.get(entidad="politica_acceso")
    assert evento.usuario == admin
    assert evento.valor_previo == {"max_intentos_fallidos": 5}
    assert evento.valor_nuevo == {"max_intentos_fallidos": 4}


def test_la_base_admite_una_sola_politica_global():
    PoliticaAcceso.vigente()
    with pytest.raises(IntegrityError):
        PoliticaAcceso.objects.create(id=2, max_intentos_fallidos=5, minutos_bloqueo=15)


def test_la_base_rechaza_una_politica_global_fuera_de_rango():
    politica = PoliticaAcceso.vigente()
    politica.max_intentos_fallidos = 1
    with pytest.raises(IntegrityError):
        politica.save()


# ---------- Excepción por cuenta ----------

def test_la_excepcion_de_una_cuenta_manda_sobre_la_global(admin, ana):
    luis = crear("luis@aza.cl")
    gestion.actualizar_politica_usuario(ana, 3, 60, desbloquear=False, por=admin)

    assert fallar(ana, 3).bloqueado
    assert not fallar(luis, 3).bloqueado  # Luis sigue con la global: 5 intentos
    ana.refresh_from_db()
    assert ana.bloqueado_hasta == AHORA + timedelta(minutes=60)


def test_un_valor_propio_vacio_usa_el_de_la_politica_global(admin, ana):
    gestion.actualizar_politica_usuario(ana, None, 90, desbloquear=False, por=admin)

    politica = politica_de(ana)

    assert politica.max_intentos == 5    # de la global
    assert politica.minutos_bloqueo == 90  # propio
    assert politica.propia


def test_quitar_la_excepcion_devuelve_la_cuenta_a_la_global(admin, ana):
    gestion.actualizar_politica_usuario(ana, 3, 60, desbloquear=False, por=admin)
    gestion.actualizar_politica_usuario(ana, None, None, desbloquear=False, por=admin)

    assert not politica_de(ana).propia
    assert not fallar(ana, 4).bloqueado


def test_el_administrador_puede_levantar_un_bloqueo(admin, ana):
    fallar(ana, 5)

    gestion.actualizar_politica_usuario(ana, None, None, desbloquear=True, por=admin)
    ana.refresh_from_db()

    assert ana.bloqueado_hasta is None
    assert ana.intentos_fallidos == 0
    assert autenticar(ana.email, CLAVE, ahora=AHORA).exitoso


def test_la_excepcion_y_el_desbloqueo_quedan_en_la_auditoria(admin, ana):
    fallar(ana, 5)
    ana.refresh_from_db()  # como la pantalla: la cuenta se lee de la base, ya bloqueada

    gestion.actualizar_politica_usuario(ana, 4, None, desbloquear=True, por=admin)

    evento = EventoAuditoria.objects.get(entidad="usuario", entidad_id=ana.pk)
    assert evento.valor_previo["intentos_fallidos"] == 5
    assert evento.valor_nuevo == {"max_intentos_propio": 4, "intentos_fallidos": 0, "bloqueado_hasta": None}


def test_la_base_rechaza_una_excepcion_fuera_de_rango(ana):
    ana.minutos_bloqueo_propio = 5000
    with pytest.raises(IntegrityError):
        ana.save()


# ---------- Pantallas (solo Administrador; los 403 los cubre test_matriz_rbac.py) ----------

def test_el_administrador_guarda_la_politica_global_desde_la_pantalla(cliente_admin):
    respuesta = cliente_admin.post(GLOBAL, {"max_intentos": 4, "minutos_bloqueo": 10} | IP_POR_DEFECTO)

    assert respuesta.status_code == 302
    politica = PoliticaAcceso.vigente()
    assert (politica.max_intentos_fallidos, politica.minutos_bloqueo) == (4, 10)


def test_la_pantalla_rechaza_valores_fuera_de_rango(cliente_admin):
    respuesta = cliente_admin.post(GLOBAL, {"max_intentos": 0, "minutos_bloqueo": 2000} | IP_POR_DEFECTO)

    assert respuesta.status_code == 200
    assert respuesta.context["formulario"].errors.keys() == {"max_intentos", "minutos_bloqueo"}
    assert PoliticaAcceso.vigente().max_intentos_fallidos == 5


def test_la_pantalla_global_muestra_la_expiracion_de_sesion(cliente_admin):
    respuesta = cliente_admin.get(GLOBAL)
    assert "SESION_MINUTOS" in respuesta.content.decode()


def test_el_administrador_fija_la_excepcion_desde_la_pantalla(cliente_admin, ana):
    respuesta = cliente_admin.post(url_cuenta(ana), {"max_intentos": 3, "minutos_bloqueo": ""})

    assert respuesta.status_code == 302
    ana.refresh_from_db()
    assert (ana.max_intentos_propio, ana.minutos_bloqueo_propio) == (3, None)


def test_la_casilla_de_desbloqueo_solo_aparece_si_la_cuenta_esta_bloqueada(cliente_admin, ana):
    assert "desbloquear" not in cliente_admin.get(url_cuenta(ana)).context["formulario"].fields

    fallar(ana, 5)
    ana.bloqueado_hasta = datetime.now(UTC) + timedelta(minutes=15)  # bloqueo vigente respecto de la hora real
    ana.save(update_fields=["bloqueado_hasta"])

    assert "desbloquear" in cliente_admin.get(url_cuenta(ana)).context["formulario"].fields
