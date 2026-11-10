"""Formulario de inicio de sesión (CU-01).

El formulario no decide nada: valida que los campos vengan completos y delega
la verificación de credenciales y el bloqueo en `servicios.autenticar()`.
"""

from django import forms
from django.contrib.auth.forms import SetPasswordForm

from .servicios import autenticar


class FormularioLogin(forms.Form):
    email = forms.EmailField(
        label="Correo institucional",
        max_length=254,
        widget=forms.EmailInput(attrs={"class": "form-control", "autofocus": True, "autocomplete": "username"}),
    )
    password = forms.CharField(
        label="Contraseña",
        strip=False,
        widget=forms.PasswordInput(attrs={"class": "form-control", "autocomplete": "current-password"}),
    )

    def __init__(self, *args, request=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.request = request
        self.resultado = None

    def clean(self):
        datos = super().clean()
        email = datos.get("email")
        password = datos.get("password")

        if email and password:
            self.resultado = autenticar(email, password, self.request)
            if self.resultado.bloqueado:
                raise forms.ValidationError(
                    f"Cuenta bloqueada temporalmente. Intente nuevamente en {self.resultado.minutos_restantes} minuto(s)."
                )
            if not self.resultado.exitoso:
                raise forms.ValidationError("Credenciales incorrectas.")
        return datos
    

class FormularioSolicitudRecuperacion(forms.Form):
    """CU-02, paso 1: la persona escribe su correo para recibir el enlace."""

    email = forms.EmailField(
        label="Correo institucional",
        max_length=254,
        widget=forms.EmailInput(attrs={"class": "form-control", "autofocus": True, "autocomplete": "email"}),
    )


class FormularioNuevaContrasena(SetPasswordForm):
    """CU-02, paso 2: nueva contraseña escrita dos veces.

    Hereda de SetPasswordForm de Django, que ya compara ambas contraseñas y aplica
    AUTH_PASSWORD_VALIDATORS (la política de ES2 §6.1). Aquí solo se ajusta el aspecto.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["new_password1"].label = "Nueva contraseña"
        self.fields["new_password2"].label = "Repite la nueva contraseña"
        for campo in self.fields.values():
            campo.widget.attrs["class"] = "form-control"