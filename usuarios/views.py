"""Vistas del módulo de usuarios: acceso (CU-01), recuperación (CU-02) y gestión (CU-11).

Las vistas son delgadas: reciben la petición, usan el formulario y responden.
Las reglas viven en servicios.py, recuperacion.py y gestion.py.
"""

from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from . import gestion, recuperacion, servicios
from .forms import (
    FiltroUsuarios,
    FormularioAsignarContrasena,
    FormularioCambiarMiContrasena,
    FormularioEditarUsuario,
    FormularioLogin,
    FormularioNuevaContrasena,
    FormularioNuevoUsuario,
    FormularioPoliticaGlobal,
    FormularioPoliticaUsuario,
    FormularioSolicitudRecuperacion,
)
from .models import EventoAcceso, PoliticaAcceso, Usuario
from .permisos import SOLO_ADMINISTRADOR, SUPERVISION, es_operador, rol_requerido

USUARIOS_POR_PAGINA = 25


def _constructor_de_enlaces(request):
    """Función que convierte un token en la URL completa del enlace (para los correos)."""
    return lambda token: request.build_absolute_uri(reverse("restablecer", args=[token]))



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


def pagina_de_inicio(usuario):
    """Primera pantalla de cada rol al entrar (observación 13 del docente, ES3).

    El Operador trabaja mirando el resultado en curso, así que entra directo al monitoreo;
    Supervisor y Administrador llegan al inicio, con los módulos de su perfil.
    """
    return "monitoreo:en_curso" if es_operador(usuario) else "inicio"


def iniciar_sesion(request):
    """CU-01: pantalla de inicio de sesión."""
    if request.user.is_authenticated:
        return redirect(pagina_de_inicio(request.user))

    if request.method == "POST":
        formulario = FormularioLogin(request.POST, request=request)
        if formulario.is_valid():  # llama a autenticar(): no invocar dos veces
            usuario = formulario.resultado.usuario
            login(request, usuario)  # crea la sesión
            return redirect(_destino_seguro(request) or pagina_de_inicio(usuario))
    else:
        formulario = FormularioLogin(request=request)

    contexto = {"formulario": formulario, "siguiente": _destino_seguro(request) or ""}
    # 429 Too Many Requests: la conexión está frenada por intentos fallidos reiterados (Robotic Systems).
    return render(request, "usuarios/login.html", contexto, status=429 if formulario.ip_frenada else 200)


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
                construir_enlace=_constructor_de_enlaces(request),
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


# ---------- Gestión de usuarios (CU-11, solo Administrador) ----------

@rol_requerido(*SOLO_ADMINISTRADOR)
def lista_usuarios(request):
    """Listado con búsqueda, filtros y paginación."""
    filtro = FiltroUsuarios(request.GET or None)
    usuarios = Usuario.objects.all()  # el manager ya trae rol y estado (select_related)
    if filtro.is_valid():
        usuarios = filtro.filtrar(usuarios)
    pagina = Paginator(usuarios, USUARIOS_POR_PAGINA).get_page(request.GET.get("pagina"))
    return render(request, "usuarios/gestion/lista.html",
                  {"filtro": filtro, "pagina": pagina, "ahora": timezone.now()})


@rol_requerido(*SOLO_ADMINISTRADOR)
def crear_usuario(request):
    if request.method == "POST":
        formulario = FormularioNuevoUsuario(request.POST)
        if formulario.is_valid():
            datos = formulario.cleaned_data
            usuario = gestion.crear_usuario(
                datos["nombre_completo"], datos["email"], datos["rol"], datos["password1"],
                por=request.user, request=request,
            )
            messages.success(
                request, f"Cuenta {usuario.email} creada con rol {usuario.rol}. "
                         "Entrégale la contraseña inicial por un canal seguro.",
            )
            return redirect("lista_usuarios")
    else:
        formulario = FormularioNuevoUsuario()
    return render(request, "usuarios/gestion/formulario.html", {"formulario": formulario, "usuario_editado": None})


@rol_requerido(*SOLO_ADMINISTRADOR)
def editar_usuario(request, pk):
    usuario = get_object_or_404(Usuario, pk=pk)
    if request.method == "POST":
        formulario = FormularioEditarUsuario(request.POST)
        if formulario.is_valid():
            try:
                gestion.editar_usuario(
                    usuario, formulario.cleaned_data["nombre_completo"], formulario.cleaned_data["rol"],
                    por=request.user, request=request,
                )
            except gestion.OperacionNoPermitida as error:
                formulario.add_error(None, str(error))
            else:
                messages.success(request, f"Se guardaron los cambios de {usuario.email}.")
                return redirect("lista_usuarios")
    else:
        formulario = FormularioEditarUsuario(initial={"nombre_completo": usuario.nombre_completo, "rol": usuario.rol})
    return render(request, "usuarios/gestion/formulario.html", {"formulario": formulario, "usuario_editado": usuario})


@rol_requerido(*SOLO_ADMINISTRADOR)
@require_POST
def cambiar_estado_usuario(request, pk):
    """Activa o desactiva. El formulario envía activo=1 o activo=0 (explícito, no un «alternar»)."""
    usuario = get_object_or_404(Usuario, pk=pk)
    activar = request.POST.get("activo") == "1"
    try:
        gestion.cambiar_estado(usuario, activar, por=request.user, request=request)
    except gestion.OperacionNoPermitida as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f"La cuenta {usuario.email} quedó {'activa' if activar else 'inactiva'}.")
    return redirect("lista_usuarios")


@rol_requerido(*SOLO_ADMINISTRADOR)
def asignar_contrasena(request, pk):
    """SC-01: el Administrador fija directamente la contraseña de OTRA cuenta.

    Para la propia se usa «Cambiar mi contraseña», que pide la contraseña actual: así, quien
    encuentre una sesión de Administrador abierta no puede quedarse con la cuenta.
    """
    usuario = get_object_or_404(Usuario, pk=pk)
    if usuario.pk == request.user.pk:
        return redirect("cambiar_mi_contrasena")
    if request.method == "POST":
        formulario = FormularioAsignarContrasena(usuario, request.POST)
        if formulario.is_valid():
            gestion.asignar_contrasena(usuario, formulario.cleaned_data["password1"], por=request.user,
                                       request=request)
            messages.success(
                request, f"Se actualizó la contraseña de {usuario.email}. Sus sesiones abiertas se cerraron; "
                         "deberá cambiarla al iniciar sesión.",
            )
            return redirect("lista_usuarios")
    else:
        formulario = FormularioAsignarContrasena(usuario)
    return render(request, "usuarios/gestion/contrasena.html", {"formulario": formulario, "usuario_editado": usuario})




@rol_requerido(*SOLO_ADMINISTRADOR)
def politica_acceso(request):
    """Política global de bloqueo por intentos fallidos, y la lista de cuentas con excepción propia."""
    politica = PoliticaAcceso.vigente()
    if request.method == "POST":
        formulario = FormularioPoliticaGlobal(request.POST)
        if formulario.is_valid():
            datos = formulario.cleaned_data
            gestion.actualizar_politica_global(
                datos["max_intentos"], datos["minutos_bloqueo"], por=request.user, request=request,
                captcha_tras=datos["captcha_tras"], max_intentos_ip=datos["max_intentos_ip"],
                ventana_ip_minutos=datos["ventana_ip_minutos"],
            )
            messages.success(request, "Se guardó la política de acceso. Rige desde el próximo intento fallido.")
            return redirect("politica_acceso")
    else:
        formulario = FormularioPoliticaGlobal(initial={
            "max_intentos": politica.max_intentos_fallidos, "minutos_bloqueo": politica.minutos_bloqueo,
            "captcha_tras": politica.captcha_tras, "max_intentos_ip": politica.max_intentos_ip,
            "ventana_ip_minutos": politica.ventana_ip_minutos,
        })
    excepciones = Usuario.objects.filter(
        Q(max_intentos_propio__isnull=False) | Q(minutos_bloqueo_propio__isnull=False),
    )
    return render(request, "usuarios/gestion/politica_acceso.html", {
        "formulario": formulario, "politica": politica, "excepciones": excepciones,
        "sesion_minutos": settings.SESION_MINUTOS,
    })


@rol_requerido(*SOLO_ADMINISTRADOR)
def politica_usuario(request, pk):
    """Excepción de una cuenta a la política global; también permite levantar su bloqueo vigente."""
    usuario = get_object_or_404(Usuario, pk=pk)
    bloqueada = servicios.esta_bloqueado(usuario, timezone.now())
    if request.method == "POST":
        formulario = FormularioPoliticaUsuario(request.POST, bloqueada=bloqueada)
        if formulario.is_valid():
            datos = formulario.cleaned_data
            gestion.actualizar_politica_usuario(
                usuario, datos["max_intentos"], datos["minutos_bloqueo"], datos.get("desbloquear", False),
                por=request.user, request=request,
            )
            messages.success(request, f"Se guardó la política de acceso de {usuario.email}.")
            return redirect("lista_usuarios")
    else:
        formulario = FormularioPoliticaUsuario(
            initial={"max_intentos": usuario.max_intentos_propio, "minutos_bloqueo": usuario.minutos_bloqueo_propio},
            bloqueada=bloqueada,
        )
    return render(request, "usuarios/gestion/politica_usuario.html", {
        "formulario": formulario, "usuario_editado": usuario, "bloqueada": bloqueada,
        "politica_global": PoliticaAcceso.vigente(), "politica": servicios.politica_de(usuario),
    })


@login_required
def cambiar_mi_contrasena(request):
    """SC-01: la persona cambia su propia contraseña. Es obligatorio si se la definió el Administrador."""
    if request.method == "POST":
        formulario = FormularioCambiarMiContrasena(request.user, request.POST)
        if formulario.is_valid():
            usuario = gestion.cambiar_contrasena_propia(
                request.user, formulario.cleaned_data["new_password1"], request=request,
            )
            update_session_auth_hash(request, usuario)  # sin esto, cambiar la clave cerraría esta sesión
            messages.success(request, "Tu contraseña fue actualizada.")
            return redirect("inicio")
    else:
        formulario = FormularioCambiarMiContrasena(request.user)
    return render(request, "usuarios/cambiar_contrasena.html", {"formulario": formulario})


# ---------- Seguridad de acceso (retroalimentación escrita de Robotic Systems) ----------

HORAS_EVENTOS = 24


@rol_requerido(*SUPERVISION)
def seguridad_acceso(request):
    """Cuentas bloqueadas ahora (con desbloqueo rápido) e intentos fallidos de las últimas 24 horas."""
    ahora = timezone.now()
    desde = ahora - timedelta(hours=HORAS_EVENTOS)
    bloqueadas = [
        {"cuenta": cuenta, "puede": gestion.puede_desbloquear(request.user, cuenta)}
        for cuenta in Usuario.objects.filter(bloqueado_hasta__gt=ahora).order_by("bloqueado_hasta")
    ]
    eventos = EventoAcceso.objects.filter(creado_en__gte=desde).select_related("usuario")
    por_ip = (eventos.filter(tipo=EventoAcceso.FALLIDO).exclude(ip=None).values("ip")
              .annotate(intentos=Count("id"), correos=Count("correo", distinct=True))
              .order_by("-intentos")[:10])
    return render(request, "usuarios/gestion/seguridad_acceso.html", {
        "bloqueadas": bloqueadas, "eventos": eventos[:100], "por_ip": por_ip, "horas": HORAS_EVENTOS,
        "total_fallidos": eventos.filter(tipo=EventoAcceso.FALLIDO).count(),
    })


@rol_requerido(*SUPERVISION)
@require_POST
def desbloquear_usuario(request, pk):
    """Desbloqueo rápido: el Supervisor (cuentas de Operador) o el Administrador (cualquier cuenta)."""
    cuenta = get_object_or_404(Usuario, pk=pk)
    if not gestion.puede_desbloquear(request.user, cuenta):
        raise PermissionDenied("Un Supervisor solo puede desbloquear cuentas de Operador.")
    gestion.desbloquear(cuenta, por=request.user, request=request)
    messages.success(request, f"Se desbloqueó la cuenta de {cuenta.nombre_completo}. Ya puede iniciar sesión.")
    return redirect("seguridad_acceso")
