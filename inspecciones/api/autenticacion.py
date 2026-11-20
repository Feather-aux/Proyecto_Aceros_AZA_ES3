"""Autenticación de la API de ingesta con TokenIngesta (RF-06 · CP-08 · STRIDE suplantación).

El sistema de captura envía su token en la cabecera:

    Authorization: Token <token>

Se calcula el hash del token recibido y se busca en token_ingesta (nunca se guarda
el token real, ver servicios_tokens.py). Si falta, no existe o está revocado: 401.
"""

from rest_framework import exceptions
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.permissions import BasePermission

from ..models import TokenIngesta
from ..servicios_tokens import hash_token

PALABRA_CLAVE = "Token"
MENSAJE_INVALIDO = "Token de ingesta inválido o revocado."


class SistemaCaptura:
    """Quién hace la petición: el cliente dueño del token (no es un usuario de Django)."""

    is_authenticated = True

    def __init__(self, token):
        self.token = token
        self.nombre = token.nombre_cliente

    def __str__(self):
        return self.nombre


class TokenIngestaAuthentication(BaseAuthentication):
    def authenticate(self, request):
        partes = get_authorization_header(request).split()
        if not partes or partes[0].lower() != PALABRA_CLAVE.lower().encode():
            return None  # no envió token: DRF responde 401 con NotAuthenticated
        if len(partes) != 2:
            raise exceptions.AuthenticationFailed(MENSAJE_INVALIDO)
        try:
            token = partes[1].decode()
        except UnicodeDecodeError:
            raise exceptions.AuthenticationFailed(MENSAJE_INVALIDO) from None

        registro = TokenIngesta.objects.filter(hash_token=hash_token(token)).first()
        # Mismo mensaje si no existe o si está revocado: no se revela cuál de los dos (anti-enumeración).
        if registro is None or not registro.activo:
            raise exceptions.AuthenticationFailed(MENSAJE_INVALIDO)
        return SistemaCaptura(registro), registro

    def authenticate_header(self, request):
        # Con esta cabecera, DRF responde 401 Unauthorized (y no 403) cuando falta el token.
        return PALABRA_CLAVE


class EsSistemaCaptura(BasePermission):
    """Solo un token de ingesta válido puede usar la vista (no basta una sesión de usuario)."""

    def has_permission(self, request, view):
        return isinstance(request.auth, TokenIngesta)
