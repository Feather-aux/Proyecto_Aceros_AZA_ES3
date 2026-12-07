"""Pruebas de las vistas de acceso (CU-01): login, logout y protección de páginas.

A diferencia de test_usuarios_acceso.py (que prueba las reglas en servicios.py),
aquí se simula un navegador: se envían peticiones HTTP y se revisa la respuesta.
Cubre los casos CP-01, CP-02, CP-03 y CP-25 de ES2 a nivel de pantalla.
"""

import pytest
from django.test import Client

from usuarios.models import Rol, Usuario

# Marca todas las pruebas del archivo como "necesitan base de datos".
pytestmark = pytest.mark.django_db

LOGIN = "/accounts/login/"
LOGOUT = "/accounts/logout/"
CLAVE = "Zx9qLm2vTb"


@pytest.fixture
def usuario():
    """Un usuario activo con rol Operador (el rol por defecto de create_user)."""
    return Usuario.objects.create_user(
        "ana@aza.cl", CLAVE, nombre_completo="Ana Pérez"
    )


def iniciar(client, email="ana@aza.cl", password=CLAVE, **extra):
    """Envía el formulario de login, como lo haría el navegador."""
    return client.post(LOGIN, {"email": email, "password": password, **extra})


def hay_sesion(client):
    """True si el cliente tiene una sesión autenticada."""
    return "_auth_user_id" in client.session


# ---------- Pantalla de login ----------

def test_login_se_muestra(client):
    respuesta = client.get(LOGIN)
    assert respuesta.status_code == 200
    assert b"Ingresar" in respuesta.content


def test_login_correcto_crea_sesion_y_redirige(client, usuario):
    # CP-01: el correo se escribe en mayúsculas a propósito (se normaliza).
    respuesta = iniciar(client, email="ANA@aza.cl")
    assert respuesta.status_code == 302
    assert respuesta.url == "/monitoreo/"  # Ana es Operador (observación 13: entra directo al monitoreo)
    assert hay_sesion(client)

    usuario.refresh_from_db()
    assert usuario.last_login is not None  # se registró el último acceso

    pagina = client.get("/")
    assert "Ana Pérez" in pagina.content.decode()
    assert "Operador" in pagina.content.decode()


def test_clave_incorrecta_no_inicia_sesion(client, usuario):
    # CP-02
    respuesta = iniciar(client, password="incorrecta")
    assert respuesta.status_code == 200  # se vuelve a mostrar el formulario
    assert "Credenciales incorrectas." in respuesta.content.decode()
    assert not hay_sesion(client)


def test_mensaje_igual_para_usuario_inexistente_y_clave_mala(client, usuario):
    """No debe poder averiguarse qué correos están registrados."""
    inexistente = iniciar(client, email="nadie@aza.cl", password="x")
    clave_mala = iniciar(client, email="ana@aza.cl", password="x")
    for respuesta in (inexistente, clave_mala):
        assert "Credenciales incorrectas." in respuesta.content.decode()
        assert "bloqueada" not in respuesta.content.decode()


def test_cinco_fallos_bloquean_la_cuenta(client, usuario):
    # CP-03
    for _ in range(4):
        pagina = iniciar(client, password="x").content.decode()
        assert "bloqueada" not in pagina

    quinto = iniciar(client, password="x").content.decode()
    assert "Cuenta bloqueada" in quinto
    assert "15 minuto" in quinto

    # Ni siquiera la clave correcta entra mientras dure el bloqueo.
    respuesta = iniciar(client)
    assert respuesta.status_code == 200
    assert not hay_sesion(client)


def test_usuario_autenticado_no_ve_el_login(client, usuario):
    iniciar(client)
    assert client.get(LOGIN).status_code == 302


# ---------- Protección de páginas y parámetro next ----------

def test_anonimo_es_enviado_al_login(client):
    # CP-25
    respuesta = client.get("/")
    assert respuesta.status_code == 302
    assert respuesta.url == "/accounts/login/?next=/"


def test_next_interno_se_respeta(client, usuario):
    respuesta = iniciar(client, next="/accounts/logout/")
    assert respuesta.status_code == 302
    assert respuesta.url == "/accounts/logout/"


def test_next_externo_se_ignora(client, usuario):
    """Protección contra open redirect: nunca se sale de nuestro sitio."""
    respuesta = iniciar(client, next="https://sitio-malo.com/x")
    assert respuesta.status_code == 302
    assert respuesta.url == "/monitoreo/"


# ---------- Primera pantalla según el rol (observación 13 del docente, ES3) ----------

@pytest.mark.parametrize("rol", [Rol.SUPERVISOR, Rol.ADMINISTRADOR])
def test_supervisor_y_administrador_entran_al_inicio(client, rol):
    Usuario.objects.create_user("jefe@aza.cl", CLAVE, nombre_completo="Jefe", rol=Rol.objects.get(nombre=rol))
    respuesta = iniciar(client, email="jefe@aza.cl")
    assert respuesta.url == "/"


def test_el_operador_entra_directo_al_monitoreo_y_lo_ve(client, usuario):
    respuesta = client.post(LOGIN, {"email": "ana@aza.cl", "password": CLAVE}, follow=True)
    assert respuesta.redirect_chain == [("/monitoreo/", 302)]
    assert respuesta.status_code == 200


def test_un_next_interno_manda_sobre_el_monitoreo_del_operador(client, usuario):
    respuesta = iniciar(client, next="/alertas/")
    assert respuesta.url == "/alertas/"


def test_operador_con_sesion_que_vuelve_al_login_va_al_monitoreo(client, usuario):
    iniciar(client)
    assert client.get(LOGIN).url == "/monitoreo/"


# ---------- Logout y CSRF ----------

def test_logout_solo_acepta_post(client, usuario):
    iniciar(client)
    assert client.get(LOGOUT).status_code == 405
    assert hay_sesion(client)  # el GET no cerró la sesión


def test_logout_cierra_la_sesion(client, usuario):
    iniciar(client)
    respuesta = client.post(LOGOUT)
    assert respuesta.status_code == 302
    assert respuesta.url == LOGIN
    assert not hay_sesion(client)


def test_post_sin_token_csrf_es_rechazado(usuario):
    # El cliente de pruebas normal desactiva CSRF; este lo exige como un navegador.
    cliente = Client(enforce_csrf_checks=True)
    respuesta = cliente.post(LOGIN, {"email": "ana@aza.cl", "password": CLAVE})
    assert respuesta.status_code == 403
