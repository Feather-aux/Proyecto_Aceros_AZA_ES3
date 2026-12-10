"""Datos que todas las plantillas necesitan (procesador de contexto de Django).

- Versión y autoría para el pie de cada pantalla (retroalimentación escrita de Robotic Systems).
- Cantidad de cuentas bloqueadas ahora, para la insignia del menú de Supervisor y Administrador
  (alertas de seguridad en tiempo real). Se calcula solo si la plantilla la usa.
"""

from django.conf import settings
from django.utils import timezone

ROLES_QUE_VEN_LA_SEGURIDAD = {"Supervisor", "Administrador"}


def aplicacion(request):
    usuario = getattr(request, "user", None)

    def cuentas_bloqueadas():
        if not (usuario and usuario.is_authenticated and usuario.rol.nombre in ROLES_QUE_VEN_LA_SEGURIDAD):
            return 0
        from usuarios.models import Usuario  # aquí: este módulo se carga antes que los modelos

        return Usuario.objects.filter(bloqueado_hasta__gt=timezone.now()).count()

    return {
        "app_nombre": settings.APP_NOMBRE,
        "app_version": settings.APP_VERSION,
        "app_commit": settings.APP_COMMIT,
        "app_equipo": settings.APP_EQUIPO,
        "cuentas_bloqueadas": cuentas_bloqueadas,  # callable: la plantilla lo evalúa solo si lo usa
    }
