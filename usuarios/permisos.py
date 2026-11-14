"""Control de acceso por rol (RF-04, RNF-03 y CU-01, flujo alternativo 3).

La verificación ocurre SIEMPRE en el servidor y en cada petición: ocultar un
enlace del menú no protege nada, porque cualquiera puede escribir la URL.
Matriz de permisos: Hoja de ruta ES3, §2 (completa la de ES2 §6.2).
"""

import logging
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import ImproperlyConfigured, PermissionDenied

from .models import Rol

logger = logging.getLogger(__name__)

# Grupos de la matriz RBAC, para no repetir listas de roles en cada vista.
TODOS = (Rol.OPERADOR, Rol.SUPERVISOR, Rol.ADMINISTRADOR)
SUPERVISION = (Rol.SUPERVISOR, Rol.ADMINISTRADOR)
SOLO_ADMINISTRADOR = (Rol.ADMINISTRADOR,)


def tiene_rol(usuario, *roles):
    """True si el usuario inició sesión y su rol está entre los indicados."""
    return usuario.is_authenticated and usuario.rol.nombre in roles


def es_operador(usuario):
    """Atajo para las vistas que muestran menos datos al Operador (p. ej., solo su turno)."""
    return tiene_rol(usuario, Rol.OPERADOR)


def rol_requerido(*roles):
    """Decorador de vistas: exige sesión iniciada y uno de los roles indicados.

    - Sin sesión: redirige al login, igual que @login_required (CP-25).
    - Con sesión pero sin el rol: 403 Forbidden (CP-23, CP-24).

    Uso:
        @rol_requerido(*SUPERVISION)
        def configurar_umbral(request): ...
    """
    # Se valida al definir la vista (al arrancar Django), no al recibir una petición:
    # un nombre mal escrito, como "Administrdor", dejaría la vista cerrada para todos.
    if not roles:
        raise ImproperlyConfigured("rol_requerido necesita al menos un rol.")
    desconocidos = set(roles) - set(TODOS)
    if desconocidos:
        raise ImproperlyConfigured(f"rol_requerido: roles desconocidos {sorted(desconocidos)}.")

    def decorador(vista):
        @wraps(vista)  # conserva el nombre y la documentación de la vista original
        def envuelta(request, *args, **kwargs):
            if not tiene_rol(request.user, *roles):
                # El detalle va al log del servidor; al usuario solo le llega el 403 (ES2 §6.4).
                logger.warning(
                    "Acceso denegado: %s (rol %s) intentó entrar a %s",
                    request.user.email, request.user.rol.nombre, request.path,
                )
                raise PermissionDenied
            return vista(request, *args, **kwargs)

        # login_required va por fuera: primero se exige sesión y recién después se mira el rol.
        return login_required(envuelta)

    return decorador
