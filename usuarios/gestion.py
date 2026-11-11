"""Gestión de usuarios por el Administrador (CU-11 · RF-05 · HU09).

Reglas:
- El Administrador crea la cuenta con nombre, correo y rol. NO escribe la contraseña:
  la persona recibe un enlace para definirla ella misma (el mismo mecanismo de CU-02).
- Puede editar el nombre y el rol. El correo no se edita: es la identidad con que se
  inicia sesión; si está mal, se desactiva la cuenta y se crea otra.
- Las cuentas se activan y desactivan, nunca se borran (conservan su historial).
- Nadie puede desactivarse a sí mismo, y siempre debe quedar al menos un Administrador
  activo: así el sistema nunca queda sin quien lo administre.
- Cada cambio queda en la bitácora de auditoría (RF-20), en la misma transacción.
"""

from django.db import transaction

from auditoria.servicios import AccionAuditoria, instantanea, registrar

from .models import EstadoUsuario, Rol, Usuario
from .recuperacion import enviar_enlace

CAMPOS_AUDITADOS = ["nombre_completo", "email", "rol", "estado"]


class OperacionNoPermitida(Exception):
    """Una regla de negocio impide la operación. El mensaje se muestra al Administrador."""


def _es_ultimo_administrador_activo(usuario):
    """True si `usuario` es el único Administrador con la cuenta activa."""
    if usuario.rol.nombre != Rol.ADMINISTRADOR or not usuario.is_active:
        return False
    otros = Usuario.objects.filter(
        rol__nombre=Rol.ADMINISTRADOR, estado__nombre=EstadoUsuario.ACTIVO,
    ).exclude(pk=usuario.pk)
    return not otros.exists()


def crear_usuario(nombre_completo, email, rol, por, construir_enlace, request=None):
    """Crea la cuenta (activa y sin contraseña utilizable) y envía el enlace de bienvenida."""
    with transaction.atomic():
        # password=None → set_password(None) deja una contraseña "no utilizable":
        # nadie puede iniciar sesión con esta cuenta hasta que use el enlace.
        usuario = Usuario.objects.create_user(email, None, nombre_completo=nombre_completo, rol=rol)
        registrar(por, AccionAuditoria.CREACION, "usuario", usuario.pk,
                  despues=instantanea(usuario, CAMPOS_AUDITADOS), request=request)
        enviar_enlace(usuario, construir_enlace, "usuarios/correo_bienvenida.txt", "Tu cuenta en Aceros AZA")
    return usuario


def editar_usuario(usuario, nombre_completo, rol, por, request=None):
    """Cambia el nombre y el rol. No se puede quitar el rol al último Administrador activo."""
    if rol.nombre != Rol.ADMINISTRADOR and _es_ultimo_administrador_activo(usuario):
        raise OperacionNoPermitida("No se puede quitar el rol de Administrador al último Administrador activo.")

    with transaction.atomic():
        antes = instantanea(usuario, CAMPOS_AUDITADOS)
        usuario.nombre_completo = nombre_completo
        usuario.rol = rol
        usuario.save(update_fields=["nombre_completo", "rol"])
        registrar(por, AccionAuditoria.MODIFICACION, "usuario", usuario.pk,
                  antes=antes, despues=instantanea(usuario, CAMPOS_AUDITADOS), request=request)
    return usuario


def cambiar_estado(usuario, activo, por, request=None):
    """Activa o desactiva la cuenta. Al desactivarla, su sesión abierta deja de servir."""
    if not activo:
        if usuario.pk == por.pk:
            raise OperacionNoPermitida("No puedes desactivar tu propia cuenta.")
        if _es_ultimo_administrador_activo(usuario):
            raise OperacionNoPermitida("No se puede desactivar al último Administrador activo.")

    nombre_estado = EstadoUsuario.ACTIVO if activo else EstadoUsuario.INACTIVO
    if usuario.estado.nombre == nombre_estado:
        return usuario  # ya estaba así: nada que hacer ni que auditar

    with transaction.atomic():
        antes = instantanea(usuario, ["estado"])
        usuario.estado = EstadoUsuario.objects.get(nombre=nombre_estado)
        usuario.save(update_fields=["estado"])
        accion = AccionAuditoria.ACTIVACION if activo else AccionAuditoria.DESACTIVACION
        registrar(por, accion, "usuario", usuario.pk,
                  antes=antes, despues=instantanea(usuario, ["estado"]), request=request)
    return usuario


def reenviar_enlace(usuario, construir_enlace):
    """Envía un enlace nuevo para definir la contraseña (anula los anteriores)."""
    if not usuario.is_active:
        raise OperacionNoPermitida("La cuenta está inactiva: actívala antes de enviar un enlace.")
    enviar_enlace(usuario, construir_enlace, "usuarios/correo_bienvenida.txt", "Tu cuenta en Aceros AZA")
