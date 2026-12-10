"""Tokens de ingesta: crear y revocar (módulo 6 del Plan ES3, Tomás).

Cubre: RF-06 · D-08 · base de CP-05 y CP-08 (token inválido).

El token real se muestra UNA sola vez, al crearlo, para configurarlo en el sistema
de captura. En la base de datos queda solo su hash (SHA-256), igual que los enlaces
de recuperación de contraseña de usuarios/recuperacion.py.
"""

import hashlib
import secrets

from django.utils import timezone

from .models import EstadoTokenIngesta, TokenIngesta


def hash_token(token):
    """Convierte el token que envía el cliente en el valor que se guarda en la base de datos."""
    return hashlib.sha256(token.encode()).hexdigest()


def _token_nuevo():
    """32 bytes aleatorios (imposible de adivinar) que no empiezan con guion.

    token_urlsafe usa letras, números, «-» y «_». Si el token empieza con «-», al escribirlo como
    `python -m simulador --token -Abc…` la terminal lo toma por otra opción y falla («expected one
    argument»). Pasa en 1 de cada 64 tokens; descartarlo y sacar otro no cambia la seguridad.
    """
    while True:
        token = secrets.token_urlsafe(32)
        if not token.startswith("-"):
            return token


def crear_token(nombre_cliente):
    """Crea un token activo para el cliente y devuelve (registro, token REAL).

    El token real no se guarda en ninguna parte: si se pierde, se crea otro y se
    revoca el anterior.
    """
    token = _token_nuevo()
    registro = TokenIngesta.objects.create(nombre_cliente=nombre_cliente, hash_token=hash_token(token))
    return registro, token


def revocar_token(registro, ahora=None):
    """Deja el token sin efecto. No se borra: sus inspecciones siguen apuntando a él (D-08).

    Revocar un token ya revocado no cambia nada (conserva la fecha original).
    """
    if not registro.activo:
        return registro
    registro.estado = EstadoTokenIngesta.objects.get(nombre=EstadoTokenIngesta.REVOCADO)
    registro.revocado_en = ahora or timezone.now()
    registro.save(update_fields=["estado", "revocado_en"])
    return registro
