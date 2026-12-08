"""Recuperación de contraseña (CU-02 · RF-03 · HU02 · CP-04).

Reglas:
- El enlace se envía al correo institucional y vence a las 24 horas.
- Sirve una sola vez: al usarlo queda marcado y no vuelve a funcionar.
- Pedir un enlace nuevo anula los anteriores que sigan pendientes.
- La respuesta al pedirlo es siempre la misma, exista o no el correo (anti-enumeración).

En la base de datos se guarda solo el HASH del token (SHA-256). El token real viaja
únicamente dentro del enlace del correo: quien lea la base no puede usar los enlaces.
"""

import hashlib
import logging
import secrets
import smtplib
from datetime import timedelta

from django.core.mail import send_mail
from django.db import transaction
from django.template.loader import render_to_string
from django.utils import timezone

from auditoria.servicios import AccionAuditoria, registrar

from .models import TokenRecuperacion, Usuario

HORAS_VIGENCIA = 24

logger = logging.getLogger(__name__)


def hash_token(token):
    """Convierte el token del enlace en el valor que se guarda en la base de datos."""
    return hashlib.sha256(token.encode()).hexdigest()


def crear_token(usuario, ahora=None):
    """Crea un token nuevo para el usuario, anula los pendientes y devuelve el token REAL."""
    ahora = ahora or timezone.now()
    # Anular los enlaces anteriores que sigan vigentes: solo el último sirve.
    vigentes = TokenRecuperacion.objects.filter(usuario=usuario, usado_en__isnull=True, expira_en__gt=ahora)
    vigentes.update(expira_en=ahora)

    token = secrets.token_urlsafe(32)  # 32 bytes aleatorios: imposible de adivinar
    TokenRecuperacion.objects.create(
        usuario=usuario,
        hash_token=hash_token(token),
        expira_en=ahora + timedelta(hours=HORAS_VIGENCIA),
    )
    return token


def solicitar_recuperacion(email, construir_enlace, ahora=None):
    """Envía el enlace si el correo pertenece a una cuenta activa. No informa si existe.

    `construir_enlace(token)` lo entrega la vista: convierte el token en la URL completa.
    Devuelve True si se envió un correo (solo para las pruebas; la vista no lo usa).
    """
    usuario = Usuario.objects.filter(email=email.strip().lower()).first()
    if usuario is None or not usuario.is_active:
        return False

    try:
        enviar_enlace(usuario, construir_enlace, "usuarios/correo_recuperacion.txt",
                      "Recuperación de contraseña · Aceros AZA", ahora)
    except (smtplib.SMTPException, OSError, UnicodeError):
        # El servidor de correo falló (credenciales, red, puerto) o la configuración es inválida (p. ej. una
        # contraseña con ñ, que SMTP no puede enviar). La persona ve la misma página
        # que siempre (anti-enumeración) y el error queda en el registro de la aplicación, con el
        # detalle técnico, para que el Administrador lo revise. Se registra el id, no el correo.
        logger.exception("No se pudo enviar el correo de recuperación a la cuenta %s", usuario.pk)
        return False
    return True


def enviar_enlace(usuario, construir_enlace, plantilla, asunto, ahora=None):
    """Crea un token y envía por correo el enlace para definir la contraseña.

    Lo usa la recuperación (CU-02). Desde SC-01 la creación de cuentas ya no envía enlace:
    el Administrador define la contraseña inicial.
    """
    token = crear_token(usuario, ahora)
    contexto = {"usuario": usuario, "enlace": construir_enlace(token), "horas": HORAS_VIGENCIA}
    send_mail(
        subject=asunto,
        message=render_to_string(plantilla, contexto),
        from_email=None,  # usa DEFAULT_FROM_EMAIL
        recipient_list=[usuario.email],
    )


def buscar_token_valido(token, ahora=None):
    """Devuelve el TokenRecuperacion si el enlace sirve todavía; si no, None."""
    ahora = ahora or timezone.now()
    registro = (
        TokenRecuperacion.objects.select_related("usuario__estado")
        .filter(hash_token=hash_token(token))
        .first()
    )
    if (
        registro is None
        or registro.usado_en is not None
        or registro.expira_en <= ahora
        or not registro.usuario.is_active
    ):
        return None
    return registro


def restablecer_contrasena(registro, nueva, ahora=None, request=None):
    """Cambia la contraseña y consume el token. Devuelve False si el token ya se había usado.

    La marca de uso se hace con un UPDATE condicionado (usado_en IS NULL): si llegan dos
    envíos a la vez, la base de datos deja pasar solo a uno.
    """
    ahora = ahora or timezone.now()
    with transaction.atomic():
        consumido = TokenRecuperacion.objects.filter(pk=registro.pk, usado_en__isnull=True).update(usado_en=ahora)
        if not consumido:
            return False
        usuario = registro.usuario
        usuario.set_password(nueva)
        # Quien demuestra que controla su correo recupera el acceso: se levanta el bloqueo.
        usuario.intentos_fallidos = 0
        usuario.bloqueado_hasta = None
        usuario.debe_cambiar_contrasena = False  # la definió la propia persona (SC-01)
        usuario.save(update_fields=["password", "intentos_fallidos", "bloqueado_hasta", "debe_cambiar_contrasena"])
        registrar(
            usuario, AccionAuditoria.MODIFICACION, "usuario", usuario.pk,
            antes={"contraseña": "(anterior)"},
            despues={"contraseña": "restablecida con enlace de recuperación"},
            request=request,
        )
    return True
