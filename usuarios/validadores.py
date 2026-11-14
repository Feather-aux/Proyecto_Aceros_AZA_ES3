"""Validadores de contraseña propios del proyecto.

ES2 §6.1 exige: mínimo 10 caracteres, con mayúscula, minúscula y número.
El largo lo valida MinimumLengthValidator (de Django, configurado en settings.py).
Aquí solo se implementa lo que Django no trae: la complejidad.
"""

from django.core.exceptions import ValidationError


class ComplejidadContrasenaValidator:
    """Exige al menos una mayúscula, una minúscula y un dígito.

    Django llama a validate() cuando se crea o cambia una contraseña, y a
    get_help_text() para mostrar la regla al usuario. Ambos métodos son
    obligatorios: así reconoce Django a un validador.
    """

    def validate(self, password, user=None):
        """Lanza ValidationError con TODOS los requisitos que faltan (no solo el primero)."""
        errores = []

        if not any(caracter.isupper() for caracter in password):
            errores.append(
                ValidationError("La contraseña debe incluir al menos una mayúscula.",
                                code="sin_mayuscula")
            )
        if not any(caracter.islower() for caracter in password):
            errores.append(
                ValidationError("La contraseña debe incluir al menos una minúscula.",
                                code="sin_minuscula")
            )
        if not any(caracter.isdigit() for caracter in password):
            errores.append(
                ValidationError("La contraseña debe incluir al menos un número.",
                                code="sin_numero")
            )

        if errores:
            raise ValidationError(errores)

    def get_help_text(self):
        return "Debe incluir al menos una mayúscula, una minúscula y un número."
