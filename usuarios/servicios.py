"""Reglas de acceso del módulo usuarios: autenticación y bloqueo por intentos fallidos.

Cubre: CU-01 (flujos alternativos 1 y 2) · RF-01 · RNF-01 · HU01 · CP-02 y CP-03.
Política (ES2 §6.1): 5 intentos fallidos consecutivos bloquean la cuenta por 15 minutos.

Las vistas no contienen estas reglas: solo llaman a `autenticar()` y muestran el resultado.
"""

import math
from dataclasses import dataclass
from datetime import timedelta

from django.contrib.auth import authenticate
from django.utils import timezone

from .models import Usuario

MAX_INTENTOS_FALLIDOS = 5
MINUTOS_BLOQUEO = 15


@dataclass
class ResultadoAcceso:
    """Lo que devuelve `autenticar()`. Hay tres casos posibles:

    - Éxito:                `usuario` tiene valor.
    - Cuenta bloqueada:     `bloqueado=True` y `minutos_restantes` indica la espera.
    - Credenciales malas:   todo en su valor por defecto (mensaje genérico, sin detalles).
    """

    usuario: Usuario | None = None
    bloqueado: bool = False
    minutos_restantes: int = 0

    @property
    def exitoso(self):
        return self.usuario is not None


def esta_bloqueado(usuario, ahora):
    """True si la cuenta tiene un bloqueo vigente en el instante `ahora`."""
    return usuario.bloqueado_hasta is not None and usuario.bloqueado_hasta > ahora


def minutos_restantes(usuario, ahora):
    """Minutos que faltan para el desbloqueo, redondeados hacia arriba (mínimo 1)."""
    segundos = (usuario.bloqueado_hasta - ahora).total_seconds()
    return max(1, math.ceil(segundos / 60))


def _registrar_fallo(usuario, ahora):
    """Suma un intento fallido y bloquea la cuenta si se llegó al máximo."""
    if usuario.bloqueado_hasta is not None and usuario.bloqueado_hasta <= ahora:
        # Un bloqueo anterior ya venció: se parte de cero.
        usuario.intentos_fallidos = 0
        usuario.bloqueado_hasta = None

    usuario.intentos_fallidos += 1
    if usuario.intentos_fallidos >= MAX_INTENTOS_FALLIDOS:
        usuario.bloqueado_hasta = ahora + timedelta(minutes=MINUTOS_BLOQUEO)
    usuario.save(update_fields=["intentos_fallidos", "bloqueado_hasta"])


def _registrar_exito(usuario):
    """Un acceso correcto borra el historial de fallos."""
    usuario.intentos_fallidos = 0
    usuario.bloqueado_hasta = None
    usuario.save(update_fields=["intentos_fallidos", "bloqueado_hasta"])


def autenticar(email, password, request=None, ahora=None):
    """Verifica las credenciales aplicando la política de bloqueo.

    `ahora` solo se usa en las pruebas, para simular el paso del tiempo sin esperar.
    """
    ahora = ahora or timezone.now()
    email = (email or "").strip().lower()
    usuario = Usuario.objects.filter(email=email).first()

    # 1. Una cuenta bloqueada se rechaza antes de mirar la contraseña (aunque sea correcta).
    if usuario is not None and esta_bloqueado(usuario, ahora):
        return ResultadoAcceso(bloqueado=True, minutos_restantes=minutos_restantes(usuario, ahora))

    # 2. Verificación de credenciales (también rechaza cuentas inactivas).
    autenticado = authenticate(request, email=email, password=password)
    if autenticado is not None:
        _registrar_exito(autenticado)
        return ResultadoAcceso(usuario=autenticado)

    # 3. Falló. Si no existe la cuenta no hay nada que contar, pero la respuesta es idéntica.
    if usuario is None:
        return ResultadoAcceso()

    _registrar_fallo(usuario, ahora)
    if esta_bloqueado(usuario, ahora):
        return ResultadoAcceso(bloqueado=True, minutos_restantes=minutos_restantes(usuario, ahora))
    return ResultadoAcceso()
