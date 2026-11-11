"""Vistas de acceso: inicio de sesión, cierre de sesión y página de inicio provisoria.

Las vistas son delgadas: reciben la petición, usan el formulario y responden.
Las reglas de acceso viven en servicios.py.
"""

from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from . import recuperacion
from .forms import FormularioLogin, FormularioNuevaContrasena, FormularioSolicitudRecuperacion


def _destino_seguro(request):
    """Devuelve la página a la que volver tras el login, o None si no es segura.

    Un enlace manipulado (?next=https://sitio-malo.com) podría llevar al usuario
    a otro sitio justo después de ingresar su contraseña: por eso se valida.
    """
    siguiente = request.POST.get("next") or request.GET.get("next")
    if siguiente and url_has_allowed_host_and_scheme(
        siguiente, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return siguiente
    return None


def iniciar_sesion(request):
    """CU-01: pantalla de inicio de sesión."""
    if request.user.is_authenticated:
        return redirect("inicio")

    if request.method == "POST":
        formulario = FormularioLogin(request.POST, request=request)
        if formulario.is_valid():  # llama a autenticar(): no invocar dos veces
            login(request, formulario.resultado.usuario)  # crea la sesión
            return redirect(_destino_seguro(request) or "inicio")
    else:
        formulario = FormularioLogin(request=request)

    contexto = {"formulario": formulario, "siguiente": _destino_seguro(request) or ""}
    return render(request, "usuarios/login.html", contexto)


@require_POST
def cerrar_sesion(request):
    """CU-01 (RF-02): cierra la sesión. Solo acepta POST para evitar cierres por enlaces ajenos."""
    logout(request)  # elimina la sesión en el servidor
    return redirect("login")


@login_required
def inicio(request):
    """Página provisoria tras el login. Será reemplazada por el dashboard de cada rol."""
    return render(request, "usuarios/inicio.html")

# ---------- Recuperación de contraseña (CU-02) ----------

def solicitar_recuperacion(request):
    """CU-02, paso 1: pide el correo y envía el enlace si corresponde."""
    if request.method == "POST":
        formulario = FormularioSolicitudRecuperacion(request.POST)
        if formulario.is_valid():
            recuperacion.solicitar_recuperacion(
                formulario.cleaned_data["email"],
                construir_enlace=lambda token: request.build_absolute_uri(reverse("restablecer", args=[token])),
            )
            # Siempre la misma respuesta, exista o no la cuenta (anti-enumeración).
            return redirect("recuperacion_enviada")
    else:
        formulario = FormularioSolicitudRecuperacion()
    return render(request, "usuarios/recuperar.html", {"formulario": formulario})


def recuperacion_enviada(request):
    """Mensaje neutro tras pedir el enlace."""
    return render(request, "usuarios/recuperar_enviado.html")


def restablecer_contrasena(request, token):
    """CU-02, paso 2: el enlace del correo lleva aquí. Pide la nueva contraseña."""
    registro = recuperacion.buscar_token_valido(token)
    if registro is None:
        return render(request, "usuarios/restablecer_invalido.html", status=400)

    if request.method == "POST":
        formulario = FormularioNuevaContrasena(registro.usuario, request.POST)
        if formulario.is_valid():
            if recuperacion.restablecer_contrasena(registro, formulario.cleaned_data["new_password1"], request=request):
                messages.success(request, "Tu contraseña fue actualizada. Ya puedes iniciar sesión.")
                return redirect("login")
            return render(request, "usuarios/restablecer_invalido.html", status=400)
    else:
        formulario = FormularioNuevaContrasena(registro.usuario)
    return render(request, "usuarios/restablecer.html", {"formulario": formulario})