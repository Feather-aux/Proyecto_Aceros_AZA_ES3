"""Protección por conexión: CAPTCHA propio y freno por IP (retroalimentación escrita de Robotic Systems).

Con la política por defecto: desde el 5.º fallo de una misma IP (en cualquier cuenta) se pide un CAPTCHA, y
en el 20.º la IP queda frenada durante la ventana de 15 minutos, con aviso a Supervisores y Administradores.
"""

from datetime import timedelta
from unittest import mock

import pytest
from django.core import mail
from django.test import RequestFactory, override_settings
from django.utils import timezone

from auditoria.servicios import ip_de
from usuarios import captcha
from usuarios.models import EventoAcceso, PoliticaAcceso, Rol, Usuario

pytestmark = pytest.mark.django_db

CLAVE = "Zx9qLm2vTb"
LOGIN = "/accounts/login/"
IP = "198.51.100.9"


@pytest.fixture
def ana():
    return Usuario.objects.create_user("ana@aza.cl", CLAVE, nombre_completo="Ana Pérez",
                                       rol=Rol.objects.get(nombre=Rol.OPERADOR))


@pytest.fixture
def supervisora():
    return Usuario.objects.create_user("sofia@aza.cl", CLAVE, nombre_completo="Sofía Rojas",
                                       rol=Rol.objects.get(nombre=Rol.SUPERVISOR))


def intentar(client, email="nadie@aza.cl", password="incorrecta", ip=IP, **extra):
    return client.post(LOGIN, {"email": email, "password": password, **extra}, REMOTE_ADDR=ip)


def fallos_previos(n, ip=IP, hace_minutos=1):
    """Simula n intentos fallidos recientes desde esa IP (más rápido que hacer n POST)."""
    cuando = timezone.now() - timedelta(minutes=hace_minutos)
    for i in range(n):
        evento = EventoAcceso.objects.create(tipo=EventoAcceso.FALLIDO, correo=f"x{i}@aza.cl", ip=ip)
        EventoAcceso.objects.filter(pk=evento.pk).update(creado_en=cuando)


def resolver(client):
    """Pide la imagen (crea el desafío en la sesión) y devuelve el resultado correcto."""
    client.get("/accounts/captcha.png", REMOTE_ADDR=IP)
    return str(client.session[captcha.CLAVE_SESION]["resultado"])


# ---------- CAPTCHA ----------

def test_sin_fallos_previos_no_se_pide_captcha(client):
    assert "captcha" not in client.get(LOGIN, REMOTE_ADDR=IP).context["formulario"].fields


def test_tras_5_fallos_desde_la_ip_se_pide_captcha(client):
    fallos_previos(5)
    respuesta = client.get(LOGIN, REMOTE_ADDR=IP)
    assert "captcha" in respuesta.context["formulario"].fields
    assert 'src="/accounts/captcha.png"' in respuesta.content.decode()


def test_otra_ip_no_hereda_el_captcha(client):
    fallos_previos(5)
    assert "captcha" not in client.get(LOGIN, REMOTE_ADDR="192.0.2.1").context["formulario"].fields


def test_los_fallos_fuera_de_la_ventana_no_cuentan(client):
    fallos_previos(5, hace_minutos=20)
    assert "captcha" not in client.get(LOGIN, REMOTE_ADDR=IP).context["formulario"].fields


def test_con_captcha_correcto_entra(client, ana):
    fallos_previos(5)
    respuesta = intentar(client, "ana@aza.cl", CLAVE, captcha=resolver(client))
    assert respuesta.status_code == 302


def test_captcha_incorrecto_no_mira_la_contrasena_y_cuenta_como_fallo(client, ana):
    fallos_previos(5)
    correcto = resolver(client)
    respuesta = intentar(client, "ana@aza.cl", CLAVE, captcha=str(int(correcto) + 1))

    assert respuesta.status_code == 200
    assert "El resultado no es correcto" in respuesta.content.decode()
    assert EventoAcceso.objects.filter(detalle="CAPTCHA incorrecto").count() == 1
    assert Usuario.objects.get(pk=ana.pk).intentos_fallidos == 0     # la cuenta no se toca


def test_el_desafio_sirve_una_sola_vez(client, ana):
    fallos_previos(5)
    respuesta = resolver(client)
    intentar(client, "ana@aza.cl", "incorrecta", captcha=respuesta)
    segunda = intentar(client, "ana@aza.cl", CLAVE, captcha=respuesta)   # mismo resultado, sin pedir imagen
    assert segunda.status_code == 200


def test_la_imagen_es_png_y_no_se_guarda_en_cache(client):
    respuesta = client.get("/accounts/captcha.png")
    assert respuesta["Content-Type"] == "image/png"
    assert respuesta.content.startswith(b"\x89PNG")
    assert "no-cache" in respuesta["Cache-Control"]


def test_un_desafio_vencido_no_vale(rf):
    solicitud = rf.get("/")
    solicitud.session = {}
    captcha.nuevo_desafio(solicitud)
    resultado = solicitud.session[captcha.CLAVE_SESION]["resultado"]
    solicitud.session[captcha.CLAVE_SESION]["creado"] -= captcha.VIGENCIA_SEGUNDOS + 1
    assert not captcha.verificar(solicitud, resultado)


# ---------- Freno por IP ----------

def test_al_llegar_al_limite_la_ip_queda_frenada_y_se_avisa(client, ana, supervisora):
    fallos_previos(19)
    intentar(client, "nadie@aza.cl", captcha=resolver(client))          # el 20.º fallo

    assert EventoAcceso.objects.filter(tipo=EventoAcceso.IP_FRENADA, ip=IP).count() == 1
    aviso, = mail.outbox
    assert aviso.to == ["sofia@aza.cl"] and IP in aviso.subject

    respuesta = intentar(client, "ana@aza.cl", CLAVE)                    # ni la clave correcta pasa
    assert respuesta.status_code == 429
    assert "Demasiados intentos fallidos desde esta conexión" in respuesta.content.decode()


def test_la_ip_frenada_se_libera_al_pasar_la_ventana(client, ana):
    fallos_previos(20, hace_minutos=16)
    assert intentar(client, "ana@aza.cl", CLAVE).status_code == 302


def test_el_administrador_ajusta_la_proteccion_por_ip(client):
    admin = Usuario.objects.create_user("gustavo@aza.cl", CLAVE, nombre_completo="Gustavo Quezada",
                                        rol=Rol.objects.get(nombre=Rol.ADMINISTRADOR))
    client.force_login(admin)
    client.post("/usuarios/politica-acceso/", {"max_intentos": 5, "minutos_bloqueo": 15, "captcha_tras": 2,
                                               "max_intentos_ip": 8, "ventana_ip_minutos": 30})
    politica = PoliticaAcceso.vigente()
    assert (politica.captcha_tras, politica.max_intentos_ip, politica.ventana_ip_minutos) == (2, 8, 30)


def test_el_captcha_debe_ir_antes_del_freno(client):
    admin = Usuario.objects.create_user("gustavo@aza.cl", CLAVE, nombre_completo="Gustavo Quezada",
                                        rol=Rol.objects.get(nombre=Rol.ADMINISTRADOR))
    client.force_login(admin)
    respuesta = client.post("/usuarios/politica-acceso/", {"max_intentos": 5, "minutos_bloqueo": 15,
                                                           "captcha_tras": 10, "max_intentos_ip": 10,
                                                           "ventana_ip_minutos": 15})
    assert "captcha_tras" in respuesta.context["formulario"].errors


# ---------- IP real detrás del balanceador de Azure ----------

@pytest.mark.parametrize("cabecera, esperada", [
    ("203.0.113.7:51234", "203.0.113.7"),
    ("1.1.1.1, 203.0.113.7:51234", "203.0.113.7"),        # la primera la puede inventar quien llama
    ("[2001:db8::1]:443", "2001:db8::1"),
    ("no-es-ip", "10.0.0.1"),                              # inválida: se usa REMOTE_ADDR
])
def test_ip_real_en_azure(cabecera, esperada):
    solicitud = RequestFactory().get("/", HTTP_X_FORWARDED_FOR=cabecera, REMOTE_ADDR="10.0.0.1")
    with override_settings(IP_DESDE_PROXY=True):
        assert ip_de(solicitud) == esperada


def test_fuera_de_azure_se_ignora_x_forwarded_for():
    solicitud = RequestFactory().get("/", HTTP_X_FORWARDED_FOR="203.0.113.7", REMOTE_ADDR="10.0.0.1")
    with override_settings(IP_DESDE_PROXY=False):
        assert ip_de(solicitud) == "10.0.0.1"


def test_si_el_aviso_de_ip_falla_el_login_sigue(client, supervisora):
    fallos_previos(19)
    with mock.patch("usuarios.avisos.send_mail", side_effect=OSError("sin red")):
        respuesta = intentar(client, "nadie@aza.cl", captcha=resolver(client))
    assert respuesta.status_code == 200
