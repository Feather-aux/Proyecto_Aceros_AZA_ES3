"""Control de acceso por rol (RF-04, RNF-03): se valida siempre en el servidor.

NOTA: cuando el módulo 1 de Gustavo (RBAC) publique su propio decorador,
este archivo puede reemplazarse por el suyo.
"""

from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied

from usuarios.models import Rol

TODOS = (Rol.OPERADOR, Rol.SUPERVISOR, Rol.ADMINISTRADOR)
SUPERVISION = (Rol.SUPERVISOR, Rol.ADMINISTRADOR)


def rol_requerido(*roles):
    """Exige sesión iniciada y uno de los roles indicados (si no: 403 Forbidden)."""

    def decorador(vista):
        @login_required
        @wraps(vista)
        def envuelta(request, *args, **kwargs):
            if request.user.rol.nombre not in roles:
                raise PermissionDenied
            return vista(request, *args, **kwargs)

        return envuelta

    return decorador


def es_operador(usuario):
    return usuario.rol.nombre == Rol.OPERADOR
