"""Crea un token de ingesta y lo muestra UNA sola vez (RF-06 · D-08).

Uso:
    python manage.py crear_token_ingesta "Simulador planta"
    python manage.py crear_token_ingesta --revocar 3

El token real no se guarda: si se pierde, se crea otro y se revoca el anterior.
"""

from django.core.management.base import BaseCommand, CommandError

from inspecciones.models import TokenIngesta
from inspecciones.servicios_tokens import crear_token, revocar_token


class Command(BaseCommand):
    help = "Crea un token de ingesta para el sistema de captura (o revoca uno con --revocar ID)."

    def add_arguments(self, parser):
        parser.add_argument("nombre_cliente", nargs="?", help="Quién usará el token, p. ej. «Simulador planta».")
        parser.add_argument("--revocar", type=int, metavar="ID", help="Revoca el token con ese id.")

    def handle(self, *args, nombre_cliente=None, revocar=None, **opciones):
        if revocar is not None:
            registro = TokenIngesta.objects.filter(pk=revocar).first()
            if registro is None:
                raise CommandError(f"No existe el token {revocar}.")
            revocar_token(registro)
            self.stdout.write(self.style.SUCCESS(f"Token {registro.pk} ({registro.nombre_cliente}) revocado."))
            return

        if not nombre_cliente or not nombre_cliente.strip():
            raise CommandError('Indique el nombre del cliente, p. ej.: crear_token_ingesta "Simulador planta"')
        registro, token = crear_token(nombre_cliente)
        self.stdout.write(self.style.SUCCESS(f"Token {registro.pk} creado para «{registro.nombre_cliente}»."))
        self.stdout.write("Cópielo ahora; no se volverá a mostrar:")
        self.stdout.write(token)
        self.stdout.write("Cabecera para la API:  Authorization: Token <token>")
