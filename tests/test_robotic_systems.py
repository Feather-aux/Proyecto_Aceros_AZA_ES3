"""Retroalimentación escrita de Robotic Systems (9-12-2026), bloque 1.

- Versión y autoría al pie de cada pantalla y página «Acerca de».
- Alertas en tiempo real al Supervisor ante bloqueos e intentos fallidos (EventoAcceso, correo e insignia).
- Desbloqueo rápido por el Supervisor de turno (solo cuentas de Operador).
"""

from datetime import timedelta

import pytest
from django.conf import settings
from django.core import mail
from django.utils import timezone

from auditoria.models import AccionAuditoria, EventoAuditoria
from usuarios.models import EventoAcceso, Rol, Usuario
from usuarios.servicios import autenticar

pytestmark = pytest.mark.django_db

CLAVE = "Zx9qLm2vTb"
LOGIN = "/accounts/login/"
SEGURIDAD = "/seguridad/"


def persona(rol, email, nombre):
    return Usuario.objects.create_user(email, CLAVE, nombre_completo=nombre, rol=Rol.objects.get(nombre=rol))


@pytest.fixture
def equipo():
    return {
        "operador": persona(Rol.OPERADOR, "ana@aza.cl", "Ana Pérez"),
        "otro_operador": persona(Rol.OPERADOR, "luis@aza.cl", "Luis Mora"),
        "supervisor": persona(Rol.SUPERVISOR, "sofia@aza.cl", "Sofía Rojas"),
        "admin": persona(Rol.ADMINISTRADOR, "gustavo@aza.cl", "Gustavo Quezada"),
    }


def fallar(client, email, veces):
    for _ in range(veces):
        client.post(LOGIN, {"email": email, "password": "incorrecta"}, REMOTE_ADDR="203.0.113.7")


# ---------- Versión y autoría ----------

def test_el_pie_de_cada_pantalla_muestra_version_y_equipo(client, equipo):
    client.force_login(equipo["operador"])
    html = client.get("/monitoreo/").content.decode()
    assert f"Versión {settings.APP_VERSION}" in html
    assert "Elaborado por Gustavo Quezada, Tomás Zúñiga, Miguel Celis" in html
    assert 'href="/acerca/"' in html


def test_el_login_tambien_muestra_la_autoria(client):
    html = client.get(LOGIN).content.decode()
    assert f"Versión {settings.APP_VERSION}" in html and "Acerca de" in html


@pytest.mark.parametrize("con_sesion", [False, True])
def test_acerca_de_con_y_sin_sesion(client, equipo, con_sesion):
    if con_sesion:
        client.force_login(equipo["supervisor"])
    respuesta = client.get("/acerca/")
    html = respuesta.content.decode()
    assert respuesta.status_code == 200
    assert "Robotic Systems Chile" in html and settings.APP_VERSION in html and "Miguel Celis" in html
    assert ("Cerrar sesión" in html) is con_sesion        # con sesión usa el marco de la aplicación


def test_el_commit_desplegado_se_muestra_si_existe(client, settings):
    settings.APP_COMMIT = "abc1234"
    assert "Commit abc1234" in client.get("/acerca/").content.decode()
    assert "(abc1234)" in client.get(LOGIN).content.decode()      # y al pie de cada pantalla


# ---------- Eventos de acceso y avisos ----------

def test_cada_intento_fallido_queda_registrado_con_su_ip(client, equipo):
    fallar(client, "ana@aza.cl", 2)
    eventos = EventoAcceso.objects.filter(tipo=EventoAcceso.FALLIDO)
    assert eventos.count() == 2
    assert {e.ip for e in eventos} == {"203.0.113.7"}
    assert eventos.first().usuario == equipo["operador"]


def test_un_correo_inexistente_tambien_queda_registrado_sin_cuenta(client, equipo):
    fallar(client, "nadie@aza.cl", 1)
    evento = EventoAcceso.objects.get()
    assert (evento.usuario, evento.correo, evento.detalle) == (None, "nadie@aza.cl", "Correo no registrado")


def test_el_bloqueo_avisa_por_correo_a_supervisores_y_administradores(client, equipo):
    fallar(client, "ana@aza.cl", 5)

    assert EventoAcceso.objects.filter(tipo=EventoAcceso.BLOQUEO, usuario=equipo["operador"]).count() == 1
    aviso, = mail.outbox
    assert sorted(aviso.to) == ["gustavo@aza.cl", "sofia@aza.cl"]       # no a otros operadores
    assert "Cuenta bloqueada: Ana Pérez" in aviso.subject
    assert "203.0.113.7" in aviso.body and "/seguridad/" in aviso.body


def test_si_el_aviso_falla_el_login_responde_igual(client, equipo, monkeypatch):
    def rompe(*_, **__):
        raise OSError("sin red")

    monkeypatch.setattr("usuarios.avisos.send_mail", rompe)
    fallar(client, "ana@aza.cl", 5)
    respuesta = client.post(LOGIN, {"email": "ana@aza.cl", "password": "incorrecta"})
    assert "Cuenta bloqueada temporalmente" in respuesta.content.decode()


def test_la_insignia_del_menu_cuenta_las_cuentas_bloqueadas(client, equipo):
    Usuario.objects.filter(pk=equipo["operador"].pk).update(bloqueado_hasta=timezone.now() + timedelta(minutes=10))
    client.force_login(equipo["supervisor"])
    html = client.get("/").content.decode()
    assert "1<span class=\"visually-hidden\"> cuentas bloqueadas</span>" in html


def test_el_operador_no_ve_la_seguridad_de_acceso_en_su_menu(client, equipo):
    client.force_login(equipo["operador"])
    assert SEGURIDAD not in client.get("/monitoreo/").content.decode()


# ---------- Pantalla y desbloqueo rápido ----------

def test_la_pantalla_lista_bloqueadas_ips_y_eventos(client, equipo):
    fallar(client, "ana@aza.cl", 5)
    client.force_login(equipo["supervisor"])
    respuesta = client.get(SEGURIDAD)
    html = respuesta.content.decode()

    assert [f["cuenta"] for f in respuesta.context["bloqueadas"]] == [equipo["operador"]]
    assert respuesta.context["por_ip"][0] == {"ip": "203.0.113.7", "intentos": 5, "correos": 1}
    assert "Cuenta bloqueada" in html and "Desbloquear" in html


def test_el_supervisor_desbloquea_a_un_operador_y_queda_auditado(client, equipo):
    fallar(client, "ana@aza.cl", 5)
    client.force_login(equipo["supervisor"])
    respuesta = client.post(f"/usuarios/{equipo['operador'].pk}/desbloquear/", follow=True)

    assert "Se desbloqueó la cuenta de Ana Pérez" in respuesta.content.decode()
    ana = Usuario.objects.get(pk=equipo["operador"].pk)
    assert (ana.bloqueado_hasta, ana.intentos_fallidos) == (None, 0)
    evento = EventoAuditoria.objects.get(accion__nombre=AccionAuditoria.MODIFICACION, entidad_id=ana.pk)
    assert evento.usuario == equipo["supervisor"]
    assert evento.valor_nuevo == {"intentos_fallidos": 0, "bloqueado_hasta": None}
    assert autenticar("ana@aza.cl", CLAVE).exitoso


def test_el_supervisor_no_puede_desbloquear_a_otro_supervisor(client, equipo):
    otra = persona(Rol.SUPERVISOR, "marta@aza.cl", "Marta Díaz")
    Usuario.objects.filter(pk=otra.pk).update(bloqueado_hasta=timezone.now() + timedelta(minutes=10))
    client.force_login(equipo["supervisor"])

    assert client.post(f"/usuarios/{otra.pk}/desbloquear/").status_code == 403
    assert Usuario.objects.get(pk=otra.pk).bloqueado_hasta is not None
    fila, = client.get(SEGURIDAD).context["bloqueadas"]
    assert not fila["puede"]                                  # la pantalla tampoco ofrece el botón


def test_el_administrador_desbloquea_cualquier_cuenta(client, equipo):
    Usuario.objects.filter(pk=equipo["supervisor"].pk).update(bloqueado_hasta=timezone.now() + timedelta(minutes=10))
    client.force_login(equipo["admin"])
    client.post(f"/usuarios/{equipo['supervisor'].pk}/desbloquear/")
    assert Usuario.objects.get(pk=equipo["supervisor"].pk).bloqueado_hasta is None


def test_desbloquear_solo_por_post(client, equipo):
    client.force_login(equipo["supervisor"])
    assert client.get(f"/usuarios/{equipo['operador'].pk}/desbloquear/").status_code == 405
