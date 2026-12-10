"""Avisos de seguridad al Supervisor y al Administrador (retroalimentación escrita de Robotic Systems).

Robotic Systems pidió «notificaciones inmediatas al supervisor ante bloqueos de cuenta o intentos fallidos
reiterados». Cada evento queda en EventoAcceso (pantalla «Seguridad de acceso», con insignia en el menú) y,
además, este módulo envía un correo a los Supervisores y Administradores activos en el momento del bloqueo.
Si el correo falla, el acceso sigue su curso: el aviso queda igual en pantalla y la falla en el registro.
"""

import logging
import smtplib

from django.core.mail import send_mail
from django.urls import reverse
from django.utils import timezone

from .models import EstadoUsuario, Rol, Usuario

logger = logging.getLogger(__name__)
ROLES_AVISADOS = [Rol.SUPERVISOR, Rol.ADMINISTRADOR]


def destinatarios(excepto=None):
    consulta = Usuario.objects.filter(rol__nombre__in=ROLES_AVISADOS, estado__nombre=EstadoUsuario.ACTIVO)
    if excepto is not None:
        consulta = consulta.exclude(pk=excepto.pk)
    return list(consulta.values_list("email", flat=True))


def avisar_bloqueo(usuario, minutos, ip=None, request=None):
    """Correo inmediato: qué cuenta se bloqueó, hasta cuándo, desde qué IP y dónde desbloquearla."""
    correos = destinatarios(excepto=usuario)
    if not correos:
        return False
    enlace = reverse("seguridad_acceso")
    if request is not None:
        enlace = request.build_absolute_uri(enlace)
    hasta = timezone.localtime(usuario.bloqueado_hasta)
    cuerpo = (
        f"La cuenta de {usuario.nombre_completo} ({usuario.rol}) quedó bloqueada por {minutos} minutos "
        f"después de {usuario.intentos_fallidos} intentos fallidos seguidos.\n\n"
        f"Bloqueada hasta: {hasta:%d-%m-%Y %H:%M}\n"
        f"Desde la IP: {ip or 'desconocida'}\n\n"
        "Si fue la misma persona que olvidó su contraseña, un Supervisor o el Administrador puede levantar el "
        f"bloqueo en «Seguridad de acceso»:\n{enlace}\n\n"
        "Si nadie reconoce estos intentos, puede tratarse de alguien probando contraseñas: avise al Administrador."
    )
    try:
        send_mail(f"Aceros AZA · Cuenta bloqueada: {usuario.nombre_completo}", cuerpo, None, correos)
    except (smtplib.SMTPException, OSError, UnicodeError):
        logger.exception("No se pudo enviar el aviso de bloqueo de la cuenta %s", usuario.pk)
        return False
    return True


def avisar_ip_frenada(ip, intentos, minutos, request=None):
    """Correo inmediato: una conexión acumuló demasiados intentos fallidos (posible ataque de fuerza bruta)."""
    correos = destinatarios()
    if not correos:
        return False
    enlace = reverse("seguridad_acceso")
    if request is not None:
        enlace = request.build_absolute_uri(enlace)
    cuerpo = (
        f"La IP {ip or 'desconocida'} acumuló {intentos} intentos fallidos de inicio de sesión en {minutos} minutos "
        "y quedó frenada hasta que pase esa ventana. Puede tratarse de un programa probando contraseñas.\n\n"
        f"Detalle de los intentos (correos usados y horas) en «Seguridad de acceso»:\n{enlace}"
    )
    try:
        send_mail(f"Aceros AZA · Intentos fallidos reiterados desde {ip}", cuerpo, None, correos)
    except (smtplib.SMTPException, OSError, UnicodeError):
        logger.exception("No se pudo enviar el aviso de IP frenada (%s)", ip)
        return False
    return True
