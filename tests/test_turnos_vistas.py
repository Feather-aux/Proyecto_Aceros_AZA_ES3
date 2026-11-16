"""Pantallas de turnos de operador (SC-01): permisos, acciones, mensajes y confirmaciones."""

from datetime import timedelta

import pytest
from django.utils import timezone

from produccion import asignaciones
from produccion.models import AsignacionTurno, Lote, MotivoCierreTurno
from recetas.models import Receta
from usuarios.models import Rol, Usuario

pytestmark = pytest.mark.django_db

TURNOS = "/lotes/turnos/"
RETROACTIVO = "/lotes/turnos/retroactivo/"


def persona(rol, nombre):
    return Usuario.objects.create_user(f"{nombre.split()[0].lower()}@aza.cl", None, nombre_completo=nombre,
                                       rol=Rol.objects.get(nombre=rol))


@pytest.fixture
def ana():
    return persona(Rol.OPERADOR, "Ana Pérez")


@pytest.fixture
def benito():
    return persona(Rol.OPERADOR, "Benito Soto")


@pytest.fixture
def supervisora():
    return persona(Rol.SUPERVISOR, "Sofía Rojas")


@pytest.fixture
def lote():
    receta = Receta.objects.create(codigo="R-06", espesor_mm=6, materialidad="SAE 1008", limite_min=170,
                                   limite_max=190)
    return Lote.objects.create(codigo="L-001", receta=receta, fecha_inicio=timezone.now() - timedelta(hours=8))


def entrar(client, usuario):
    client.force_login(usuario)
    return client


# ---------- Operador: tomar y entregar desde Monitoreo en curso ----------

def test_el_operador_ve_el_panel_y_toma_el_lote(client, ana, lote):
    entrar(client, ana)
    html = client.get("/monitoreo/").content.decode()
    assert "Operador a cargo de cada lote" in html
    assert "¿Quedar a cargo del lote L-001 desde ahora?" in html          # pide confirmación

    respuesta = client.post(f"/lotes/{lote.pk}/tomar/", follow=True)
    assert "Quedaste a cargo del lote L-001" in respuesta.content.decode()
    assert asignaciones.asignacion_abierta(lote).operador == ana
    assert "a tu cargo" in client.get("/monitoreo/").content.decode()


def test_el_panel_avisa_que_tomar_un_lote_ocupado_es_un_relevo(client, ana, benito, lote):
    asignaciones.iniciar_turno(lote, ana, por=ana)
    html = entrar(client, benito).get("/monitoreo/").content.decode()
    assert "Relevarás a Ana Pérez" in html


def test_el_operador_entrega_su_turno(client, ana, lote):
    turno = asignaciones.iniciar_turno(lote, ana, por=ana, ahora=timezone.now() - timedelta(minutes=5))
    respuesta = entrar(client, ana).post(f"/lotes/turnos/{turno.pk}/entregar/", follow=True)
    assert "Entregaste el lote L-001" in respuesta.content.decode()
    turno.refresh_from_db()
    assert turno.motivo_cierre.nombre == MotivoCierreTurno.ENTREGA


def test_un_operador_no_entrega_el_turno_de_otro(client, ana, benito, lote):
    turno = asignaciones.iniciar_turno(lote, ana, por=ana)
    respuesta = entrar(client, benito).post(f"/lotes/turnos/{turno.pk}/entregar/", follow=True)
    assert "Solo puedes entregar tu propio turno" in respuesta.content.decode()
    turno.refresh_from_db()
    assert turno.abierta


def test_tomar_y_entregar_solo_aceptan_post(client, ana, lote):
    turno = asignaciones.iniciar_turno(lote, ana, por=ana)
    entrar(client, ana)
    assert client.get(f"/lotes/{lote.pk}/tomar/").status_code == 405
    assert client.get(f"/lotes/turnos/{turno.pk}/entregar/").status_code == 405


def test_un_supervisor_no_toma_lotes_a_su_nombre(client, supervisora, lote):
    respuesta = entrar(client, supervisora).post(f"/lotes/{lote.pk}/tomar/", follow=True)
    assert "no tiene rol Operador" in respuesta.content.decode()
    assert not AsignacionTurno.objects.exists()


# ---------- Supervisión: pantalla de turnos ----------

@pytest.mark.parametrize("rol, codigo", [(Rol.OPERADOR, 403), (Rol.SUPERVISOR, 200), (Rol.ADMINISTRADOR, 200)])
def test_la_pantalla_de_turnos_es_de_supervision(client, rol, codigo):
    entrar(client, persona(rol, f"{rol} Prueba"))
    assert client.get(TURNOS).status_code == codigo
    assert client.get(RETROACTIVO).status_code == codigo


def test_el_supervisor_asigna_releva_y_cierra(client, ana, benito, supervisora, lote):
    entrar(client, supervisora)
    html = client.get(TURNOS).content.decode()
    assert "Sin operador a cargo" in html

    client.post(f"/lotes/{lote.pk}/asignar/", {"operador": ana.pk})
    assert asignaciones.asignacion_abierta(lote).operador == ana

    html = client.get(TURNOS).content.decode()
    assert "se cerrará como relevo" in html and "¿Cerrar el turno de Ana Pérez" in html

    client.post(f"/lotes/{lote.pk}/asignar/", {"operador": benito.pk})
    turno = asignaciones.asignacion_abierta(lote)
    assert turno.operador == benito

    respuesta = client.post(f"/lotes/turnos/{turno.pk}/entregar/", {"next": TURNOS}, follow=True)
    assert respuesta.redirect_chain[-1][0] == TURNOS
    assert "Se cerró el turno de Benito Soto" in respuesta.content.decode()
    turno.refresh_from_db()
    assert turno.motivo_cierre.nombre == MotivoCierreTurno.CIERRE_SUPERVISOR


def test_asignar_sin_elegir_operador_avisa(client, supervisora, lote):
    respuesta = entrar(client, supervisora).post(f"/lotes/{lote.pk}/asignar/", {"operador": ""}, follow=True)
    assert "Elige un operador activo" in respuesta.content.decode()


def test_el_historial_filtra_por_operador(client, ana, benito, supervisora, lote):
    asignaciones.iniciar_turno(lote, ana, por=ana, ahora=timezone.now() - timedelta(hours=3))
    asignaciones.iniciar_turno(lote, benito, por=benito)
    entrar(client, supervisora)
    assert client.get(TURNOS).context["pagina"].paginator.count == 2
    assert client.get(TURNOS, {"operador": ana.pk}).context["pagina"].paginator.count == 1


def test_registrar_un_turno_pasado(client, ana, supervisora, lote):
    inicio = timezone.localtime(lote.fecha_inicio + timedelta(minutes=30))
    fin = inicio + timedelta(hours=2)
    entrar(client, supervisora)
    assert "¿Registrar este turno pasado?" in client.get(RETROACTIVO).content.decode()
    respuesta = client.post(RETROACTIVO, {
        "lote": lote.pk, "operador": ana.pk,
        "inicio": inicio.strftime("%Y-%m-%dT%H:%M"), "fin": fin.strftime("%Y-%m-%dT%H:%M"),
    }, follow=True)
    assert "Turno registrado: Ana Pérez en el lote L-001" in respuesta.content.decode()
    assert AsignacionTurno.objects.get().regularizada


def test_un_turno_pasado_que_se_cruza_muestra_el_error(client, ana, benito, supervisora, lote):
    asignaciones.iniciar_turno(lote, benito, por=benito, ahora=lote.fecha_inicio + timedelta(minutes=10))
    inicio = timezone.localtime(lote.fecha_inicio + timedelta(minutes=30))
    respuesta = entrar(client, supervisora).post(RETROACTIVO, {
        "lote": lote.pk, "operador": ana.pk,
        "inicio": inicio.strftime("%Y-%m-%dT%H:%M"),
        "fin": (inicio + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M"),
    })
    assert respuesta.status_code == 200
    assert "ya tiene un operador a cargo" in respuesta.content.decode()


def test_el_detalle_del_lote_muestra_sus_turnos(client, ana, lote):
    asignaciones.iniciar_turno(lote, ana, por=ana)
    admin = persona(Rol.ADMINISTRADOR, "Admin Planta")
    html = entrar(client, admin).get(f"/lotes/{lote.pk}/").content.decode()
    assert "Turnos de operador" in html and "Ana Pérez" in html and "En curso" in html
