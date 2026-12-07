"""Pruebas de la recuperación de contraseña (CU-02 · RF-03 · HU02 · CP-04).

Dos niveles, igual que con el login:
- Reglas (usuarios/recuperacion.py): se llaman las funciones y se controla el reloj con `ahora`.
- Pantallas: se simula el navegador con `client` y se lee el correo enviado en `mail.outbox`.
"""

import re
from datetime import UTC, datetime, timedelta

import pytest
from django.core import mail

from usuarios.models import EstadoUsuario, TokenRecuperacion, Usuario
from usuarios.recuperacion import (
    HORAS_VIGENCIA,
    buscar_token_valido,
    crear_token,
    hash_token,
    restablecer_contrasena,
    solicitar_recuperacion,
)

pytestmark = pytest.mark.django_db

CLAVE = "Zx9qLm2vTb"
NUEVA = "Acero2026Planta"
AHORA = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)


@pytest.fixture
def usuario():
    return Usuario.objects.create_user("ana@aza.cl", CLAVE, nombre_completo="Ana Pérez")


def enlace_falso(token):
    return f"http://testserver/accounts/recuperar/{token}/"


def token_del_correo():
    """Extrae el token del enlace que llegó en el último correo enviado."""
    return re.search(r"/accounts/recuperar/([\w-]+)/", mail.outbox[-1].body).group(1)


# ---------- Reglas: pedir el enlace ----------

def test_un_correo_registrado_recibe_el_enlace(usuario):
    assert solicitar_recuperacion("ANA@aza.cl ", enlace_falso, ahora=AHORA)
    assert len(mail.outbox) == 1
    correo = mail.outbox[0]
    assert correo.to == ["ana@aza.cl"]
    assert "/accounts/recuperar/" in correo.body
    assert "24 horas" in correo.body


def test_el_correo_de_texto_no_escapa_caracteres_especiales(usuario):
    """El correo es texto plano: «O'Higgins» no debe llegar como «O&#x27;Higgins»."""
    usuario.nombre_completo = "Bernardo O'Higgins & Cía"
    usuario.save()
    solicitar_recuperacion("ana@aza.cl", enlace_falso, ahora=AHORA)
    assert "Hola, Bernardo O'Higgins & Cía:" in mail.outbox[0].body


def test_un_correo_desconocido_no_recibe_nada(usuario):
    assert not solicitar_recuperacion("nadie@aza.cl", enlace_falso, ahora=AHORA)
    assert mail.outbox == []


def test_una_cuenta_inactiva_no_recibe_enlace(usuario):
    usuario.estado = EstadoUsuario.objects.get(nombre=EstadoUsuario.INACTIVO)
    usuario.save()
    assert not solicitar_recuperacion("ana@aza.cl", enlace_falso, ahora=AHORA)
    assert mail.outbox == []


def test_en_la_base_se_guarda_el_hash_y_no_el_token(usuario):
    token = crear_token(usuario, ahora=AHORA)
    registro = TokenRecuperacion.objects.get(usuario=usuario)
    assert registro.hash_token == hash_token(token)
    assert registro.hash_token != token
    assert len(registro.hash_token) == 64  # SHA-256 en hexadecimal


def test_el_enlace_vence_en_24_horas(usuario):
    crear_token(usuario, ahora=AHORA)
    registro = TokenRecuperacion.objects.get(usuario=usuario)
    assert registro.expira_en == AHORA + timedelta(hours=HORAS_VIGENCIA)


def test_pedir_un_enlace_nuevo_anula_el_anterior(usuario):
    viejo = crear_token(usuario, ahora=AHORA)
    nuevo = crear_token(usuario, ahora=AHORA + timedelta(minutes=5))
    momento = AHORA + timedelta(minutes=6)
    assert buscar_token_valido(viejo, ahora=momento) is None
    assert buscar_token_valido(nuevo, ahora=momento) is not None


# ---------- Reglas: validez del enlace ----------

def test_el_enlace_sirve_justo_antes_de_vencer(usuario):
    token = crear_token(usuario, ahora=AHORA)
    casi = AHORA + timedelta(hours=HORAS_VIGENCIA) - timedelta(seconds=1)
    assert buscar_token_valido(token, ahora=casi) is not None


def test_el_enlace_vencido_no_sirve(usuario):
    token = crear_token(usuario, ahora=AHORA)
    vencido = AHORA + timedelta(hours=HORAS_VIGENCIA)
    assert buscar_token_valido(token, ahora=vencido) is None


def test_un_token_inventado_no_sirve(usuario):
    crear_token(usuario, ahora=AHORA)
    assert buscar_token_valido("token-inventado", ahora=AHORA) is None


def test_el_enlace_de_una_cuenta_desactivada_no_sirve(usuario):
    token = crear_token(usuario, ahora=AHORA)
    usuario.estado = EstadoUsuario.objects.get(nombre=EstadoUsuario.INACTIVO)
    usuario.save()
    assert buscar_token_valido(token, ahora=AHORA) is None


# ---------- Reglas: usar el enlace ----------

def test_restablecer_cambia_la_contrasena_y_consume_el_token(usuario):
    token = crear_token(usuario, ahora=AHORA)
    registro = buscar_token_valido(token, ahora=AHORA)

    assert restablecer_contrasena(registro, NUEVA, ahora=AHORA)

    usuario.refresh_from_db()
    assert usuario.check_password(NUEVA)
    assert not usuario.check_password(CLAVE)
    registro.refresh_from_db()
    assert registro.usado_en == AHORA


def test_el_enlace_sirve_una_sola_vez(usuario):
    # CP-04: «Enlace válido una sola vez».
    token = crear_token(usuario, ahora=AHORA)
    registro = buscar_token_valido(token, ahora=AHORA)
    assert restablecer_contrasena(registro, NUEVA, ahora=AHORA)

    assert buscar_token_valido(token, ahora=AHORA) is None
    # Aunque alguien guardara el objeto de antes, el UPDATE condicionado lo detiene.
    assert not restablecer_contrasena(registro, "OtraClave2026x", ahora=AHORA)
    usuario.refresh_from_db()
    assert usuario.check_password(NUEVA)


def test_restablecer_levanta_el_bloqueo_por_intentos(usuario):
    usuario.intentos_fallidos = 5
    usuario.bloqueado_hasta = AHORA + timedelta(minutes=15)
    usuario.save()
    registro = buscar_token_valido(crear_token(usuario, ahora=AHORA), ahora=AHORA)

    restablecer_contrasena(registro, NUEVA, ahora=AHORA)

    usuario.refresh_from_db()
    assert usuario.intentos_fallidos == 0
    assert usuario.bloqueado_hasta is None


# ---------- Pantallas: el recorrido completo ----------

def test_recorrido_completo_desde_el_login(client, usuario):
    # 1. El login ofrece el enlace «¿Olvidó su contraseña?» (HU02).
    assert "/accounts/recuperar/" in client.get("/accounts/login/").content.decode()

    # 2. Pide el enlace: siempre termina en la misma página neutra.
    respuesta = client.post("/accounts/recuperar/", {"email": "ana@aza.cl"})
    assert respuesta.status_code == 302
    assert respuesta.url == "/accounts/recuperar/enviado/"
    assert len(mail.outbox) == 1

    # 3. Abre el enlace del correo y escribe la nueva contraseña dos veces.
    url = f"/accounts/recuperar/{token_del_correo()}/"
    assert client.get(url).status_code == 200
    respuesta = client.post(url, {"new_password1": NUEVA, "new_password2": NUEVA})
    assert respuesta.status_code == 302
    assert respuesta.url == "/accounts/login/"

    # 4. El login muestra el aviso y acepta la contraseña nueva.
    assert "Tu contraseña fue actualizada" in client.get("/accounts/login/").content.decode()
    respuesta = client.post("/accounts/login/", {"email": "ana@aza.cl", "password": NUEVA})
    assert respuesta.status_code == 302
    assert respuesta.url == "/monitoreo/"  # Ana es Operador: entra directo al monitoreo

def test_la_respuesta_es_igual_exista_o_no_el_correo(client, usuario):
    existe = client.post("/accounts/recuperar/", {"email": "ana@aza.cl"})
    no_existe = client.post("/accounts/recuperar/", {"email": "nadie@aza.cl"})
    assert existe.status_code == no_existe.status_code == 302
    assert existe.url == no_existe.url
    assert len(mail.outbox) == 1  # solo se envió a la cuenta real


def test_el_enlace_usado_muestra_la_pagina_de_enlace_invalido(client, usuario):
    client.post("/accounts/recuperar/", {"email": "ana@aza.cl"})
    url = f"/accounts/recuperar/{token_del_correo()}/"
    client.post(url, {"new_password1": NUEVA, "new_password2": NUEVA})

    respuesta = client.get(url)
    assert respuesta.status_code == 400
    assert "El enlace no es válido" in respuesta.content.decode()


def test_la_politica_de_contrasena_se_aplica_y_el_token_no_se_gasta(client, usuario):
    client.post("/accounts/recuperar/", {"email": "ana@aza.cl"})
    url = f"/accounts/recuperar/{token_del_correo()}/"

    respuesta = client.post(url, {"new_password1": "corta", "new_password2": "corta"})
    assert respuesta.status_code == 200  # vuelve el formulario con los errores
    assert "al menos 10 caracteres" in respuesta.content.decode()
    # El enlace sigue sirviendo para un segundo intento con una contraseña válida.
    assert client.get(url).status_code == 200


def test_las_contrasenas_deben_coincidir(client, usuario):
    client.post("/accounts/recuperar/", {"email": "ana@aza.cl"})
    url = f"/accounts/recuperar/{token_del_correo()}/"
    respuesta = client.post(url, {"new_password1": NUEVA, "new_password2": "Acero2026Plantx"})
    assert respuesta.status_code == 200
    usuario.refresh_from_db()
    assert usuario.check_password(CLAVE)


def test_cambiar_la_contrasena_cierra_las_sesiones_abiertas(client, usuario):
    """Si alguien había entrado con la contraseña vieja, pierde la sesión."""
    from django.test import Client

    otro_navegador = Client()
    otro_navegador.force_login(usuario)
    assert otro_navegador.get("/").status_code == 200

    client.post("/accounts/recuperar/", {"email": "ana@aza.cl"})
    url = f"/accounts/recuperar/{token_del_correo()}/"
    client.post(url, {"new_password1": NUEVA, "new_password2": NUEVA})

    assert otro_navegador.get("/").status_code == 302
