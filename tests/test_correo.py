"""Envío de correo de la recuperación de contraseña (CU-02 · observación 1 del docente, ES3).

En la demostración la recuperación no funcionó: sin EMAIL_HOST el enlace sale en la consola.
Estas pruebas cubren el comando probar_correo, que verifica el SMTP antes de usarlo, y que una
falla del servidor de correo no rompa la página (error 500) ni revele si la cuenta existe.
"""

import smtplib
from unittest import mock

import pytest
from django.core import mail
from django.core.management import CommandError, call_command
from django.test import override_settings

from usuarios.models import Usuario

pytestmark = pytest.mark.django_db

RECUPERAR = "/accounts/recuperar/"
SMTP = {"default": {"BACKEND": "django.core.mail.backends.smtp.EmailBackend",
                    "OPTIONS": {"host": "smtp.ejemplo.cl", "port": 587, "username": "aza@ejemplo.cl",
                                "password": "x", "use_tls": True, "timeout": 10}}}


def test_probar_correo_envia_un_mensaje_de_prueba(capsys):
    call_command("probar_correo", "ana@aza.cl")

    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == ["ana@aza.cl"]
    assert "Correo enviado a ana@aza.cl" in capsys.readouterr().out


def test_probar_correo_avisa_si_el_correo_sale_por_consola(capsys):
    call_command("probar_correo", "ana@aza.cl")
    assert "NO llegará al destino" in capsys.readouterr().out


@override_settings(MAILERS=SMTP)
def test_probar_correo_muestra_el_servidor_smtp_sin_la_contrasena(capsys):
    with mock.patch("usuarios.management.commands.probar_correo.send_mail"):
        call_command("probar_correo", "ana@aza.cl")
    salida = capsys.readouterr().out
    assert "smtp.ejemplo.cl:587" in salida
    assert "aza@ejemplo.cl" in salida
    assert "password" not in salida.lower()


def test_probar_correo_explica_por_que_fallo():
    rechazo = smtplib.SMTPAuthenticationError(535, b"Username and Password not accepted")
    with (mock.patch("usuarios.management.commands.probar_correo.send_mail", side_effect=rechazo),
          pytest.raises(CommandError, match="Username and Password not accepted")):
        call_command("probar_correo", "ana@aza.cl")


@pytest.mark.parametrize("falla", [smtplib.SMTPAuthenticationError(535, b"no"), TimeoutError("sin respuesta")])
def test_si_el_smtp_falla_la_pagina_responde_igual_y_queda_registrado(client, caplog, falla):
    Usuario.objects.create_user("ana@aza.cl", "Zx9qLm2vTb", nombre_completo="Ana Pérez")

    with mock.patch("usuarios.recuperacion.send_mail", side_effect=falla):
        respuesta = client.post(RECUPERAR, {"email": "ana@aza.cl"})
    inexistente = client.post(RECUPERAR, {"email": "nadie@aza.cl"})

    assert respuesta.status_code == 302                  # no hay error 500
    assert respuesta.url == inexistente.url              # misma respuesta que una cuenta inexistente
    assert "No se pudo enviar el correo de recuperación" in caplog.text
    assert "ana@aza.cl" not in caplog.text               # el registro no expone el correo
