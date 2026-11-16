"""Cambio de contraseña propio y obligatorio (corrección del hallazgo 2 de SC-01).

- Si el Administrador definió la contraseña (al crear la cuenta o al cambiarla), la persona debe
  cambiarla al entrar: el sistema la lleva a «Cambiar mi contraseña» desde cualquier página.
- Cambiar la contraseña propia exige la actual y una nueva distinta, con la política de ES2 §6.1.
- La recuperación por correo (CU-02) también cuenta como contraseña propia.
"""

import pytest
from django.test import Client

from auditoria.models import AccionAuditoria, EventoAuditoria
from usuarios import gestion, recuperacion
from usuarios.models import Rol, Usuario

pytestmark = pytest.mark.django_db

CAMBIAR = "/accounts/cambiar-contrasena/"
CLAVE = "Zx9qLm2vTb"
NUEVA = "Acero2026Planta"


def crear(rol=Rol.OPERADOR, email="ana@aza.cl", **extra):
    return Usuario.objects.create_user(email, CLAVE, nombre_completo="Ana Pérez",
                                       rol=Rol.objects.get(nombre=rol), **extra)


def cambiar(cliente, actual=CLAVE, nueva=NUEVA, repeticion=None):
    return cliente.post(CAMBIAR, {"old_password": actual, "new_password1": nueva,
                                  "new_password2": repeticion or nueva})


@pytest.fixture
def admin():
    return crear(Rol.ADMINISTRADOR, "admin@aza.cl")


# ---------- Quién queda obligado ----------

def test_la_cuenta_creada_por_el_administrador_debe_cambiar_la_contrasena(admin):
    ana = gestion.crear_usuario("Ana Pérez", "ana@aza.cl", Rol.objects.get(nombre=Rol.OPERADOR), CLAVE, por=admin)
    assert ana.debe_cambiar_contrasena


def test_la_contrasena_asignada_por_el_administrador_obliga_a_cambiarla(admin):
    ana = crear()
    gestion.asignar_contrasena(ana, NUEVA, por=admin)
    ana.refresh_from_db()
    assert ana.debe_cambiar_contrasena


def test_recuperar_la_contrasena_por_correo_cuenta_como_propia():
    ana = crear(debe_cambiar_contrasena=True)
    recuperacion.crear_token(ana)
    registro = ana.tokens_recuperacion.get()
    assert recuperacion.restablecer_contrasena(registro, NUEVA)
    ana.refresh_from_db()
    assert not ana.debe_cambiar_contrasena


# ---------- El sistema lo exige ----------

@pytest.mark.parametrize("url", ["/", "/monitoreo/", "/alertas/", "/usuarios/"])
def test_con_la_contrasena_del_administrador_toda_pagina_lleva_al_cambio(client, admin, url):
    admin.debe_cambiar_contrasena = True
    admin.save()
    client.force_login(admin)
    respuesta = client.get(url)
    assert respuesta.status_code == 302
    assert respuesta.url == CAMBIAR


def test_la_pagina_de_cambio_y_cerrar_sesion_siguen_disponibles(client):
    client.force_login(crear(debe_cambiar_contrasena=True))
    assert client.get(CAMBIAR).status_code == 200
    assert client.post("/accounts/logout/").url == "/accounts/login/"


def test_despues_de_cambiarla_se_usa_el_sistema_sin_cerrar_sesion(client):
    ana = crear(debe_cambiar_contrasena=True)
    client.force_login(ana)
    respuesta = cambiar(client)
    assert respuesta.status_code == 302 and respuesta.url == "/"
    assert client.get("/monitoreo/").status_code == 200  # la sesión sigue: update_session_auth_hash

    ana.refresh_from_db()
    assert ana.check_password(NUEVA) and not ana.debe_cambiar_contrasena
    evento = EventoAuditoria.objects.get(accion__nombre=AccionAuditoria.MODIFICACION)
    assert (evento.usuario, evento.entidad_id) == (ana, ana.pk)
    assert evento.valor_nuevo == {"contraseña": "cambiada por la propia persona"}
    assert NUEVA not in str(evento.valor_nuevo)


# ---------- Validaciones ----------

@pytest.mark.parametrize("actual, nueva, repeticion, campo", [
    ("Otra2026Clave", NUEVA, None, "old_password"),   # la actual no es correcta
    (CLAVE, CLAVE, None, "new_password1"),            # la nueva es igual a la actual
    (CLAVE, NUEVA, "Distinta2026X", "new_password2"),  # las dos nuevas no coinciden
    (CLAVE, "corta", None, "new_password2"),          # no cumple la política (Django la marca en la repetición)
])
def test_el_cambio_propio_se_valida(client, actual, nueva, repeticion, campo):
    ana = crear(debe_cambiar_contrasena=True)
    client.force_login(ana)
    respuesta = cambiar(client, actual, nueva, repeticion)
    assert respuesta.status_code == 200
    assert campo in respuesta.context["formulario"].errors
    ana.refresh_from_db()
    assert ana.check_password(CLAVE) and ana.debe_cambiar_contrasena


def test_sin_sesion_no_se_puede_cambiar():
    respuesta = Client().get(CAMBIAR)
    assert respuesta.status_code == 302
    assert respuesta.url.startswith("/accounts/login/")
