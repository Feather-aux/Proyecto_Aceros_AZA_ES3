"""Cambio de contraseña obligatorio (SC-01).

Cuando el Administrador define la contraseña de una persona (al crear la cuenta o al cambiarla),
el Administrador la conoce. Hasta que la persona ponga una propia, este middleware la lleva a
«Cambiar mi contraseña» desde cualquier página. Solo puede usar esa página y cerrar sesión.
"""

from django.shortcuts import redirect

PERMITIDAS = {"cambiar_mi_contrasena", "logout"}


class CambioDeContrasenaObligatorio:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, vista, args, kwargs):
        """Corre justo antes de cada vista, cuando Django ya sabe qué URL se pidió."""
        usuario = request.user
        if (usuario.is_authenticated and usuario.debe_cambiar_contrasena
                and request.resolver_match.url_name not in PERMITIDAS):
            return redirect("cambiar_mi_contrasena")
        return None  # sigue normal
