"""Gestión de usuarios por el Administrador (CU-11 · RF-05 · HU09).

Reglas:
- El Administrador crea la cuenta con nombre, correo, rol y CONTRASEÑA INICIAL (SC-01).
  La contraseña cumple la misma política que cualquier otra (ES2 §6.1, AUTH_PASSWORD_VALIDATORS).
- El Administrador puede cambiar directamente la contraseña de cualquier cuenta (SC-01):
  la nueva clave anula los enlaces de recuperación pendientes, levanta un bloqueo por intentos
  fallidos y cierra las sesiones abiertas de esa persona (Django invalida la sesión al cambiar el hash).
- La bitácora registra QUE la contraseña cambió y quién la cambió, nunca la contraseña ni su hash.
- Puede editar el nombre y el rol. El correo no se edita: es la identidad con que se
  inicia sesión; si está mal, se desactiva la cuenta y se crea otra.
- Las cuentas se activan y desactivan, nunca se borran (conservan su historial).
- Nadie puede desactivarse a sí mismo, y siempre debe quedar al menos un Administrador
  activo: así el sistema nunca queda sin quien lo administre.
- Cada cambio queda en la bitácora de auditoría (RF-20), en la misma transacción.
- Política de acceso (Robotic Systems): el Administrador fija los intentos fallidos permitidos y
  los minutos de bloqueo, para todos (política global) o como excepción de una cuenta.
"""

from django.db import transaction
from django.utils import timezone

from auditoria.servicios import AccionAuditoria, instantanea, registrar

from .models import EstadoUsuario, PoliticaAcceso, Rol, TokenRecuperacion, Usuario

CAMPOS_AUDITADOS = ["nombre_completo", "email", "rol", "estado"]
CAMPOS_POLITICA = ["max_intentos_fallidos", "minutos_bloqueo", "captcha_tras", "max_intentos_ip",
                   "ventana_ip_minutos"]
CAMPOS_POLITICA_PROPIA = ["max_intentos_propio", "minutos_bloqueo_propio"]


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


def crear_usuario(nombre_completo, email, rol, password, por, request=None):
    """Crea la cuenta activa con la contraseña inicial que definió el Administrador.

    La contraseña ya viene validada por el formulario (política de ES2 §6.1). Se guarda solo
    su hash (set_password, dentro de create_user) y no aparece en la auditoría.
    """
    with transaction.atomic():
        usuario = Usuario.objects.create_user(
            email, password, nombre_completo=nombre_completo, rol=rol,
            debe_cambiar_contrasena=True,  # la clave la conoce el Administrador: se cambia al entrar
        )
        registrar(por, AccionAuditoria.CREACION, "usuario", usuario.pk,
                  despues=instantanea(usuario, CAMPOS_AUDITADOS), request=request)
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
        if not activo:
            # SC-01: una cuenta inactiva no sigue a cargo de un lote. Se importa aquí para que
            # usuarios (módulo base) no dependa de producción al cargarse.
            from produccion.asignaciones import cerrar_turnos_abiertos

            cerrar_turnos_abiertos(usuario, por=por, request=request)
    return usuario


def asignar_contrasena(usuario, password, por, request=None, ahora=None):
    """El Administrador fija directamente una contraseña nueva para `usuario` (SC-01).

    - Anula los enlaces de recuperación pendientes: la clave vigente es la que fijó el Administrador.
    - Levanta el bloqueo por intentos fallidos: quien la recibe debe poder entrar de inmediato.
    - Queda en la auditoría como Modificación, igual que la recuperación (CU-02): se registra
      que la contraseña cambió y quién la cambió, nunca el valor.
    """
    ahora = ahora or timezone.now()
    with transaction.atomic():
        TokenRecuperacion.objects.filter(
            usuario=usuario, usado_en__isnull=True, expira_en__gt=ahora,
        ).update(expira_en=ahora)
        usuario.set_password(password)
        usuario.intentos_fallidos = 0
        usuario.bloqueado_hasta = None
        usuario.debe_cambiar_contrasena = True  # la clave la conoce el Administrador: se cambia al entrar
        usuario.save(update_fields=["password", "intentos_fallidos", "bloqueado_hasta", "debe_cambiar_contrasena"])
        registrar(
            por, AccionAuditoria.MODIFICACION, "usuario", usuario.pk,
            antes={"contraseña": "(anterior)"},
            despues={"contraseña": "asignada por el Administrador"},
            request=request,
        )
    return usuario




def cambiar_contrasena_propia(usuario, nueva, request=None):
    """La persona cambia su propia contraseña (SC-01). Deja de estar obligada a cambiarla.

    La nueva ya viene validada por el formulario (contraseña actual correcta y política de ES2 §6.1).
    """
    with transaction.atomic():
        usuario.set_password(nueva)
        usuario.debe_cambiar_contrasena = False
        usuario.save(update_fields=["password", "debe_cambiar_contrasena"])
        registrar(
            usuario, AccionAuditoria.MODIFICACION, "usuario", usuario.pk,
            antes={"contraseña": "(anterior)"},
            despues={"contraseña": "cambiada por la propia persona"},
            request=request,
        )
    return usuario


def actualizar_politica_global(max_intentos, minutos_bloqueo, por, request=None, **proteccion_ip):
    """Cambia la política global. Rige desde el próximo intento fallido de cada cuenta.

    Un bloqueo que ya está vigente mantiene su hora de término: no se alarga ni se acorta.
    """
    with transaction.atomic():
        politica = PoliticaAcceso.vigente()
        antes = instantanea(politica, CAMPOS_POLITICA)
        politica.max_intentos_fallidos = max_intentos
        politica.minutos_bloqueo = minutos_bloqueo
        for campo in ("captcha_tras", "max_intentos_ip", "ventana_ip_minutos"):
            if campo in proteccion_ip:  # Robotic Systems: protección por conexión
                setattr(politica, campo, proteccion_ip[campo])
        politica.save()
        registrar(por, AccionAuditoria.MODIFICACION, "politica_acceso", politica.pk,
                  antes=antes, despues=instantanea(politica, CAMPOS_POLITICA), request=request)
    return politica


def actualizar_politica_usuario(usuario, max_intentos, minutos_bloqueo, desbloquear, por, request=None):
    """Fija (o quita, con None) la excepción de una cuenta y, si se pide, levanta su bloqueo vigente."""
    campos = CAMPOS_POLITICA_PROPIA + (["intentos_fallidos", "bloqueado_hasta"] if desbloquear else [])
    with transaction.atomic():
        antes = instantanea(usuario, campos)
        usuario.max_intentos_propio = max_intentos
        usuario.minutos_bloqueo_propio = minutos_bloqueo
        if desbloquear:
            usuario.intentos_fallidos = 0
            usuario.bloqueado_hasta = None
        usuario.save(update_fields=campos)
        registrar(por, AccionAuditoria.MODIFICACION, "usuario", usuario.pk,
                  antes=antes, despues=instantanea(usuario, campos), request=request)
    return usuario


# ---------- Desbloqueo rápido (retroalimentación escrita de Robotic Systems) ----------

def puede_desbloquear(quien, cuenta):
    """El Administrador desbloquea cualquier cuenta; el Supervisor de turno, las de Operador.

    Así un operador bloqueado no detiene la línea esperando al Administrador, y un Supervisor no puede
    levantar el bloqueo de cuentas con más permisos que las de su equipo.
    """
    if quien.rol.nombre == Rol.ADMINISTRADOR:
        return True
    return quien.rol.nombre == Rol.SUPERVISOR and cuenta.rol.nombre == Rol.OPERADOR


def desbloquear(usuario, por, request=None):
    """Levanta el bloqueo vigente y borra los intentos fallidos. Queda en la auditoría con quién lo hizo."""
    campos = ["intentos_fallidos", "bloqueado_hasta"]
    with transaction.atomic():
        usuario = Usuario.objects.select_for_update().get(pk=usuario.pk)
        antes = instantanea(usuario, campos)
        usuario.intentos_fallidos = 0
        usuario.bloqueado_hasta = None
        usuario.save(update_fields=campos)
        registrar(por, AccionAuditoria.MODIFICACION, "usuario", usuario.pk,
                  antes=antes, despues=instantanea(usuario, campos), request=request)
    return usuario
