"""Envía un correo de prueba con la configuración actual (CU-02: verificar el SMTP de punta a punta).

Uso, en la terminal donde corre la aplicación (en Azure: consola SSH de App Service):

    python manage.py probar_correo destino@ejemplo.cl

Dice por dónde sale el correo (SMTP o consola) y, si el servidor lo rechaza, muestra el motivo.
No envía ningún enlace de recuperación: es solo un mensaje de prueba.
"""

import smtplib

from django.conf import settings
from django.core.mail import send_mail
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone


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
        except (smtplib.SMTPException, OSError) as error:
            raise CommandError(f"El servidor de correo rechazó el envío: {error}") from error

        self.stdout.write(self.style.SUCCESS(
            f"Correo enviado a {destino}. Revisa la bandeja de entrada y la carpeta de spam."))
