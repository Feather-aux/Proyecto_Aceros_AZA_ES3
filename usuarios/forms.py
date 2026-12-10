"""Formularios del módulo de usuarios: login (CU-01), recuperación (CU-02) y gestión (CU-11).

Los formularios no deciden reglas de negocio: validan que los datos vengan completos y
bien formados, y delegan las decisiones en los servicios (servicios.py, recuperacion.py
y gestion.py).
"""

from django import forms
from django.contrib.auth import password_validation
from django.contrib.auth.forms import PasswordChangeForm, SetPasswordForm
from django.db import models

from . import captcha
from .limites import (
    CAPTCHA_MAX,
    CAPTCHA_MIN,
    INTENTOS_MAX,
    INTENTOS_MIN,
    IP_INTENTOS_MAX,
    IP_INTENTOS_MIN,
    MINUTOS_MAX,
    MINUTOS_MIN,
    VENTANA_MAX,
    VENTANA_MIN,
)
from .models import EstadoUsuario, Rol, Usuario
from .servicios import autenticar, estado_ip, registrar_fallo_sin_cuenta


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
        # Robotic Systems: tras varios fallos desde esta IP se pide un CAPTCHA; en el límite, la IP se frena.
        self.ip = estado_ip(request) if request is not None else None
        self.ip_frenada = bool(self.ip and self.ip.frenada)
        if self.ip and self.ip.pide_captcha:
            self.fields["captcha"] = forms.CharField(
                label="Resultado de la operación de la imagen", max_length=4,
                widget=forms.TextInput(attrs={"class": "form-control", "inputmode": "numeric",
                                              "autocomplete": "off"}),
            )

    def clean(self):
        datos = super().clean()
        email = datos.get("email")
        password = datos.get("password")

        if self.ip_frenada:
            # Ni siquiera se revisa la contraseña: así un programa no puede seguir probando.
            raise forms.ValidationError(
                f"Demasiados intentos fallidos desde esta conexión. Intente nuevamente en "
                f"{self.ip.minutos_ventana} minuto(s) o pida ayuda a su Supervisor."
            )
        captcha_mal = "captcha" in self.fields and email and password and not captcha.verificar(
            self.request, datos.get("captcha", ""))
        if captcha_mal:
            registrar_fallo_sin_cuenta(email, self.request, "CAPTCHA incorrecto")
            self.add_error("captcha", "El resultado no es correcto. Resuelva la nueva operación.")
            return datos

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


class FormularioCambiarMiContrasena(PasswordChangeForm):
    """SC-01: la persona cambia su propia contraseña. Pide la actual, como exige cualquier cambio propio.

    Hereda de PasswordChangeForm de Django: revisa la contraseña actual, que las dos nuevas coincidan
    y la política de ES2 §6.1. Aquí se agrega que la nueva sea distinta de la actual.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["old_password"].label = "Contraseña actual"
        self.fields["new_password1"].label = "Nueva contraseña"
        self.fields["new_password2"].label = "Repite la nueva contraseña"
        for campo in self.fields.values():
            campo.widget.attrs["class"] = "form-control"

    def clean(self):
        datos = super().clean()
        actual, nueva = datos.get("old_password"), datos.get("new_password1")
        if actual and nueva and actual == nueva:
            self.add_error("new_password1", "La nueva contraseña debe ser distinta de la actual.")
        return datos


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


def _campo_contrasena(etiqueta, ayuda=""):
    return forms.CharField(
        label=etiqueta, strip=False, help_text=ayuda,
        # new-password: el navegador no autocompleta la clave del Administrador en la cuenta de otra persona.
        widget=forms.PasswordInput(attrs={"class": "form-control", "autocomplete": "new-password"}),
    )


class ContrasenaAsignadaMixin:
    """Dos campos de contraseña que deben coincidir y cumplir la política de ES2 §6.1 (SC-01).

    La política se valida contra la cuenta de destino (`usuario_para_validar()`): así el validador de
    similitud rechaza una clave parecida al nombre o al correo de ESA persona, no del Administrador.
    """

    def usuario_para_validar(self):
        raise NotImplementedError

    def clean(self):
        datos = super().clean()
        clave, repeticion = datos.get("password1"), datos.get("password2")
        if clave and repeticion and clave != repeticion:
            self.add_error("password2", "Las contraseñas no coinciden.")
        elif clave:
            try:
                password_validation.validate_password(clave, self.usuario_para_validar())
            except forms.ValidationError as error:
                self.add_error("password1", error)
        return datos


class FormularioNuevoUsuario(ContrasenaAsignadaMixin, forms.Form):
    """CU-11 (modificado por SC-01): el Administrador registra la cuenta y su contraseña inicial."""

    nombre_completo = _campo_nombre()
    email = forms.EmailField(
        label="Correo institucional", max_length=254,
        widget=forms.EmailInput(attrs={"class": "form-control", "autocomplete": "off"}),
    )
    rol = _campo_rol()
    password1 = _campo_contrasena("Contraseña inicial", password_validation.password_validators_help_text_html())
    password2 = _campo_contrasena("Repite la contraseña")

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        # Se compara ya normalizado: «Ana@AZA.cl» y «ana@aza.cl» son la misma cuenta.
        if Usuario.objects.filter(email=email).exists():
            raise forms.ValidationError("Ya existe una cuenta con este correo.")
        return email

    def usuario_para_validar(self):
        # La cuenta todavía no existe: basta un objeto en memoria con su nombre y correo.
        return Usuario(email=self.cleaned_data.get("email", ""),
                       nombre_completo=self.cleaned_data.get("nombre_completo", ""))


class FormularioAsignarContrasena(ContrasenaAsignadaMixin, forms.Form):
    """SC-01: el Administrador cambia directamente la contraseña de una cuenta."""

    password1 = _campo_contrasena("Nueva contraseña", password_validation.password_validators_help_text_html())
    password2 = _campo_contrasena("Repite la nueva contraseña")

    def __init__(self, usuario, *args, **kwargs):
        self.usuario = usuario
        super().__init__(*args, **kwargs)

    def usuario_para_validar(self):
        return self.usuario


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


# ---------- Política de acceso (RNF-01 · retroalimentación de Robotic Systems) ----------

def _campo_intentos(requerido, ayuda):
    return forms.IntegerField(
        label="Intentos fallidos permitidos", required=requerido, help_text=ayuda,
        min_value=INTENTOS_MIN, max_value=INTENTOS_MAX,
        widget=forms.NumberInput(attrs={"class": "form-control"}),
    )


def _campo_minutos(requerido, ayuda):
    return forms.IntegerField(
        label="Minutos de bloqueo", required=requerido, help_text=ayuda,
        min_value=MINUTOS_MIN, max_value=MINUTOS_MAX,
        widget=forms.NumberInput(attrs={"class": "form-control"}),
    )


def _campo_entero(etiqueta, minimo, maximo, ayuda):
    return forms.IntegerField(label=etiqueta, min_value=minimo, max_value=maximo, help_text=ayuda,
                              widget=forms.NumberInput(attrs={"class": "form-control"}))


class FormularioPoliticaGlobal(forms.Form):
    """La política que se aplica a todas las cuentas que no tienen una excepción propia."""

    max_intentos = _campo_intentos(True, f"Entre {INTENTOS_MIN} y {INTENTOS_MAX}. "
                                         "Al llegar a este número, la cuenta se bloquea.")
    minutos_bloqueo = _campo_minutos(True, f"Entre {MINUTOS_MIN} y {MINUTOS_MAX} (24 horas).")
    # Protección por conexión (Robotic Systems): CAPTCHA y límite de intentos desde una misma IP.
    captcha_tras = _campo_entero("CAPTCHA desde el intento fallido n.º", CAPTCHA_MIN, CAPTCHA_MAX,
                                 "Fallos desde una misma IP, en cualquier cuenta, antes de pedir el CAPTCHA.")
    max_intentos_ip = _campo_entero("Intentos fallidos por IP", IP_INTENTOS_MIN, IP_INTENTOS_MAX,
                                    "Al llegar a este número, la IP queda frenada y se avisa al Supervisor.")
    ventana_ip_minutos = _campo_entero("Ventana de conteo por IP (minutos)", VENTANA_MIN, VENTANA_MAX,
                                       "Se cuentan los fallos de los últimos minutos indicados.")

    def clean(self):
        datos = super().clean()
        if (datos.get("captcha_tras") is not None and datos.get("max_intentos_ip") is not None
                and datos["captcha_tras"] >= datos["max_intentos_ip"]):
            self.add_error("captcha_tras", "Debe ser menor que los intentos por IP: el CAPTCHA va antes del freno.")
        return datos


class FormularioPoliticaUsuario(forms.Form):
    """Excepción de una cuenta. Un campo vacío significa «usar el valor de la política global»."""

    max_intentos = _campo_intentos(False, f"Entre {INTENTOS_MIN} y {INTENTOS_MAX}. Vacío: usa la política global.")
    minutos_bloqueo = _campo_minutos(False, f"Entre {MINUTOS_MIN} y {MINUTOS_MAX}. Vacío: usa la política global.")
    desbloquear = forms.BooleanField(
        label="Levantar ahora el bloqueo vigente", required=False,
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )

    def __init__(self, *args, bloqueada=False, **kwargs):
        super().__init__(*args, **kwargs)
        if not bloqueada:
            del self.fields["desbloquear"]  # solo se ofrece si la cuenta está bloqueada ahora
