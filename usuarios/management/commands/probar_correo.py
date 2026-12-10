"""Envía un correo de prueba con la configuración actual (CU-02: verificar el SMTP de punta a punta).

Uso, en la terminal donde corre la aplicación (en Azure: consola SSH de App Service):

    python manage.py probar_correo destino@ejemplo.cl

Dice por dónde sale el correo (SMTP o consola) y, si el servidor lo rechaza, muestra el motivo.
No envía ningún enlace de recuperación: es solo un mensaje de prueba.
"""

import smtplib
from email.utils import parseaddr

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.utils import timezone


def problemas_de_configuracion(opciones_smtp, remitente):
    """Errores de configuración que se detectan sin conectarse. Nunca muestra la contraseña."""
    problemas = []
    if not opciones_smtp.get("password", "").isascii():
        problemas.append(
            "EMAIL_HOST_PASSWORD tiene caracteres que el servidor de correo no acepta (ñ, tildes u otros). "
            "Gmail no acepta la contraseña normal de la cuenta: hay que usar una «contraseña de aplicación» "
            "(16 letras, en myaccount.google.com/apppasswords, con la verificación en dos pasos activada)."
        )
    try:
        validate_email(parseaddr(remitente)[1])
    except ValidationError:
        problemas.append(f"DEFAULT_FROM_EMAIL no es un correo válido ({remitente!r}): debe ser la misma cuenta "
                         "de EMAIL_HOST_USER, por ejemplo nombre@gmail.com.")
    return problemas


class Command(BaseCommand):
    help = "Envía un correo de prueba con la configuración EMAIL_* actual para verificar el SMTP."

    def add_arguments(self, parser):
        parser.add_argument("destino", help="Correo que recibirá el mensaje de prueba.")

    def handle(self, *args, destino, **opciones):
        correo = settings.MAILERS["default"]
        if correo["BACKEND"].endswith("smtp.EmailBackend"):
            opciones_smtp = correo["OPTIONS"]
            self.stdout.write(f"Saldrá por SMTP: {opciones_smtp['host']}:{opciones_smtp['port']} "
                              f"como {opciones_smtp['username'] or '(sin usuario)'}, "
                              f"remitente {settings.DEFAULT_FROM_EMAIL}.")
            problemas = problemas_de_configuracion(opciones_smtp, settings.DEFAULT_FROM_EMAIL)
            if problemas:
                raise CommandError("Revisa el .env (o la configuración de App Service):\n- " + "\n- ".join(problemas))
        else:
            self.stdout.write(self.style.WARNING(
                "EMAIL_HOST no está definido: el correo se mostrará en esta consola y NO llegará al destino."))

        try:
            send_mail(
                subject="Prueba de correo · Aceros AZA",
                message=f"Correo de prueba del sistema de monitoreo de Aceros AZA, enviado el "
                        f"{timezone.localtime():%d-%m-%Y %H:%M}. Si lo recibes, la recuperación de "
                        "contraseña puede enviar sus enlaces.",
                from_email=None,  # DEFAULT_FROM_EMAIL
                recipient_list=[destino],
            )
        except (smtplib.SMTPException, OSError, UnicodeError) as error:
            raise CommandError(f"El servidor de correo rechazó el envío: {error}") from error

        self.stdout.write(self.style.SUCCESS(
            f"Correo enviado a {destino}. Revisa la bandeja de entrada y la carpeta de spam."))
