"""Formularios del módulo de usuarios: login (CU-01), recuperación (CU-02) y gestión (CU-11).

Los formularios no deciden reglas de negocio: validan que los datos vengan completos y
bien formados, y delegan las decisiones en los servicios (servicios.py, recuperacion.py
y gestion.py).
"""

from django import forms
from django.contrib.auth.forms import SetPasswordForm
from django.db import models

from .models import EstadoUsuario, Rol, Usuario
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
                minutos = self.resultado.minutos_restantes
                raise forms.ValidationError(
                    f"Cuenta bloqueada temporalmente. Intente nuevamente en {minutos} minuto(s)."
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


# ---------- Gestión de usuarios (CU-11) ----------

def _campo_rol():
    return forms.ModelChoiceField(
        queryset=Rol.objects.all(), empty_label=None,
        widget=forms.Select(attrs={"class": "form-select"}),
    )


def _campo_nombre():
    return forms.CharField(
        label="Nombre completo", max_length=150,
        widget=forms.TextInput(attrs={"class": "form-control", "autocomplete": "off"}),
    )


class FormularioNuevoUsuario(forms.Form):
    """CU-11: el Administrador registra una cuenta. La contraseña la define la persona."""

    nombre_completo = _campo_nombre()
    email = forms.EmailField(
        label="Correo institucional", max_length=254,
        widget=forms.EmailInput(attrs={"class": "form-control", "autocomplete": "off"}),
    )
    rol = _campo_rol()

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        # Se compara ya normalizado: «Ana@AZA.cl» y «ana@aza.cl» son la misma cuenta.
        if Usuario.objects.filter(email=email).exists():
            raise forms.ValidationError("Ya existe una cuenta con este correo.")
        return email


class FormularioEditarUsuario(forms.Form):
    """CU-11: el Administrador cambia el nombre o el rol. El correo no se edita."""

    nombre_completo = _campo_nombre()
    rol = _campo_rol()


class FiltroUsuarios(forms.Form):
    """Búsqueda en el listado. Todos los campos son opcionales."""

    q = forms.CharField(
        label="Buscar", required=False, max_length=100,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Nombre o correo"}),
    )
    rol = forms.ModelChoiceField(
        queryset=Rol.objects.all(), required=False, empty_label="Todos",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    estado = forms.ModelChoiceField(
        queryset=EstadoUsuario.objects.all(), required=False, empty_label="Todos",
        widget=forms.Select(attrs={"class": "form-select"}),
    )

    def filtrar(self, usuarios):
        """Aplica los filtros que vengan llenos. Usar solo si is_valid()."""
        datos = self.cleaned_data
        if datos.get("q"):
            usuarios = usuarios.filter(
                models.Q(nombre_completo__icontains=datos["q"]) | models.Q(email__icontains=datos["q"])
            )
        if datos.get("rol"):
            usuarios = usuarios.filter(rol=datos["rol"])
        if datos.get("estado"):
            usuarios = usuarios.filter(estado=datos["estado"])
        return usuarios

