"""Pruebas del control de acceso por rol (RF-04, RNF-03): CP-23 a CP-27 de ES2 §7.2.2.

Como el decorador todavía no protege ninguna pantalla real, este archivo define
sus propias vistas de prueba y sus propias rutas (urlpatterns, más abajo).
"""

from datetime import timedelta

import pytest
from django.conf import settings
from django.contrib.sessions.models import Session
from django.core.exceptions import ImproperlyConfigured
from django.http import HttpResponse
from django.urls import include, path
from django.utils import timezone

from usuarios.models import EstadoUsuario, Rol, Usuario
from usuarios.permisos import (
    SOLO_ADMINISTRADOR,
    SUPERVISION,
    TODOS,
    es_operador,
    rol_requerido,
    tiene_rol,
)

# ---------- Vistas y rutas solo para estas pruebas ----------


@rol_requerido(*SOLO_ADMINISTRADOR)
def vista_admin(request):
    """Simula la gestión de usuarios (CU-11): solo Administrador."""
    return HttpResponse("panel de administración")


@rol_requerido(*SUPERVISION)
def vista_supervision(request):
    """Simula la configuración del umbral (CU-12): Supervisor y Administrador."""
    return HttpResponse("configuración del umbral")


@rol_requerido(*TODOS)
def vista_todos(request):
    """Simula el monitoreo en curso (CU-03): cualquier rol con sesión."""
    return HttpResponse("monitoreo")


urlpatterns = [
    path("prueba/admin/", vista_admin),
    path("prueba/supervision/", vista_supervision),
    path("prueba/todos/", vista_todos),
    path("", include("aceros_aza.urls")),  # login y el menú de la página 403 necesitan todas las rutas
]

# Todas las pruebas usan la base de datos y las rutas de ESTE archivo.
pytestmark = [pytest.mark.django_db, pytest.mark.urls(__name__)]

CLAVE = "Zx9qLm2vTb"


def crear(rol, email=None):
    """Crea un usuario activo con el rol indicado."""
    return Usuario.objects.create_user(
        email or f"{rol.lower()}@aza.cl",
        CLAVE,
        nombre_completo=f"Usuario {rol}",
        rol=Rol.objects.get(nombre=rol),
    )


# ---------- Matriz completa: rol x vista ----------

@pytest.mark.parametrize("rol, url, codigo", [
    (Rol.OPERADOR, "/prueba/todos/", 200),
    (Rol.OPERADOR, "/prueba/supervision/", 403),
    (Rol.OPERADOR, "/prueba/admin/", 403),          # CP-23
    (Rol.SUPERVISOR, "/prueba/todos/", 200),
    (Rol.SUPERVISOR, "/prueba/supervision/", 200),
    (Rol.SUPERVISOR, "/prueba/admin/", 403),
    (Rol.ADMINISTRADOR, "/prueba/todos/", 200),
    (Rol.ADMINISTRADOR, "/prueba/supervision/", 200),
    (Rol.ADMINISTRADOR, "/prueba/admin/", 200),
])
def test_matriz_de_acceso_por_rol(client, rol, url, codigo):
    client.force_login(crear(rol))
    assert client.get(url).status_code == codigo


def test_el_403_no_muestra_el_contenido_protegido(client):
    client.force_login(crear(Rol.OPERADOR))
    respuesta = client.get("/prueba/admin/")
    assert respuesta.status_code == 403
    assert b"panel de administraci" not in respuesta.content


def test_el_rol_se_exige_tambien_en_post(client):
    # CP-24: el permiso no depende del método HTTP.
    client.force_login(crear(Rol.SUPERVISOR))
    assert client.post("/prueba/admin/", {"x": "1"}).status_code == 403


# ---------- Sesión: ausente, expirada o manipulada ----------

def test_sin_sesion_redirige_al_login(client):
    # CP-25: primero se exige sesión; el rol ni siquiera se consulta.
    respuesta = client.get("/prueba/admin/")
    assert respuesta.status_code == 302
    assert respuesta.url == "/accounts/login/?next=/prueba/admin/"


def test_sesion_expirada_redirige_al_login(client):
    # CP-26: se simula que pasó el plazo de inactividad.
    client.force_login(crear(Rol.ADMINISTRADOR))
    Session.objects.update(expire_date=timezone.now() - timedelta(seconds=1))
    respuesta = client.get("/prueba/admin/")
    assert respuesta.status_code == 302
    assert respuesta.url.startswith("/accounts/login/")


def test_cookie_de_sesion_manipulada_se_trata_como_anonima(client):
    # CP-27: una cookie inventada no corresponde a ninguna sesión válida.
    client.force_login(crear(Rol.ADMINISTRADOR))
    client.cookies[settings.SESSION_COOKIE_NAME] = "cookie-inventada-por-un-atacante"
    respuesta = client.get("/prueba/admin/")
    assert respuesta.status_code == 302
    assert respuesta.url.startswith("/accounts/login/")


def test_usuario_desactivado_pierde_el_acceso_en_la_siguiente_peticion(client):
    """Si el Administrador desactiva una cuenta (CU-11), su sesión abierta deja de servir."""
    admin = crear(Rol.ADMINISTRADOR)
    client.force_login(admin)
    assert client.get("/prueba/admin/").status_code == 200

    admin.estado = EstadoUsuario.objects.get(nombre=EstadoUsuario.INACTIVO)
    admin.save()
    assert client.get("/prueba/admin/").status_code == 302


def test_el_acceso_denegado_queda_en_el_log(client, caplog):
    client.force_login(crear(Rol.OPERADOR))
    with caplog.at_level("WARNING", logger="usuarios.permisos"):
        client.get("/prueba/admin/")
    assert "operador@aza.cl" in caplog.text
    assert "/prueba/admin/" in caplog.text


# ---------- El decorador en sí ----------

def test_un_rol_mal_escrito_falla_al_definir_la_vista():
    with pytest.raises(ImproperlyConfigured):
        rol_requerido("Administrdor")


def test_sin_roles_falla_al_definir_la_vista():
    with pytest.raises(ImproperlyConfigured):
        rol_requerido()


def test_el_decorador_conserva_el_nombre_de_la_vista():
    assert vista_admin.__name__ == "vista_admin"
    assert "CU-11" in vista_admin.__doc__


# ---------- Funciones auxiliares ----------

def test_tiene_rol_y_es_operador():
    operador, supervisor = crear(Rol.OPERADOR), crear(Rol.SUPERVISOR)
    assert es_operador(operador)
    assert not es_operador(supervisor)
    assert tiene_rol(supervisor, *SUPERVISION)
    assert not tiene_rol(operador, *SUPERVISION)


def test_un_anonimo_no_tiene_ningun_rol():
    from django.contrib.auth.models import AnonymousUser

    assert not tiene_rol(AnonymousUser(), *TODOS)
    assert not es_operador(AnonymousUser())
