"""Turnos de operador: quién estuvo a cargo de cada lote y en qué horario (SC-01).

Cubre: RF-21 (iniciar y entregar turno) · RF-22 (atribución, junto con la ingesta) · RF-27 (regularizar)
· RN-09 (sin solapes) · RN-10 (la atribución es una copia) · RN-12 (solo operadores activos).

Reglas:
- Un operador activo toma a cargo un lote ABIERTO. Si otro operador lo tenía, es un RELEVO: el turno
  anterior se cierra en el mismo instante y en la misma transacción.
- El propio operador entrega su turno. Un Supervisor o Administrador puede cerrar un turno olvidado
  y también dejar a un operador a cargo (por ejemplo, al empezar el turno de planta).
- Al cerrar un lote se cierra su turno en curso.
- Un Supervisor puede registrar después un turno que no se marcó (turno retroactivo). Solo atribuye
  las inspecciones de ese horario que estaban SIN operador; las ya atribuidas no cambian (RN-10).
- Cada cambio queda en la bitácora del lote (RF-15) y en la auditoría (RF-20), en la misma transacción.
"""

from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from auditoria.servicios import AccionAuditoria, instantanea, registrar
from usuarios.models import Rol

from .errores import OperacionNoPermitida
from .models import AsignacionTurno, EstadoLote, Lote, MotivoCierreTurno, TipoEventoLote
from .servicios import registrar_evento_lote

__all__ = [
    "OperacionNoPermitida", "asignacion_abierta", "asignacion_vigente", "cerrar_por_cierre_de_lote",
    "cerrar_turnos_abiertos",
    "entregar_turno", "iniciar_turno", "lotes_abiertos_con_turno", "registrar_turno_retroactivo",
    "turno_que_se_cruza",
]

CAMPOS_AUDITADOS = ["lote", "operador", "inicio", "fin", "motivo_cierre", "regularizada"]
HORAS_TURNO_LARGO = 12  # un turno abierto por más tiempo probablemente se olvidó de entregar
ROLES_SUPERVISION = (Rol.SUPERVISOR, Rol.ADMINISTRADOR)


# ---------- Consultas que usan otros módulos (contrato con la ingesta) ----------

def asignacion_vigente(lote_id, momento):
    """Turno a cargo del lote en ese instante, o None. Intervalo [inicio, fin): en un relevo, manda quien entra."""
    return (
        AsignacionTurno.objects.filter(lote_id=lote_id, inicio__lte=momento)
        .filter(Q(fin__isnull=True) | Q(fin__gt=momento))
        .first()
    )


def asignacion_abierta(lote):
    """Turno en curso del lote, o None."""
    return AsignacionTurno.objects.filter(lote=lote, fin__isnull=True).first()


def lotes_abiertos_con_turno(ahora=None):
    """Lotes abiertos con su turno en curso (o None), con dos consultas en total.

    Cada elemento: {"lote", "asignacion", "larga"}; «larga» marca un turno abierto hace más de
    HORAS_TURNO_LARGO horas (probablemente se olvidó de entregar).
    """
    ahora = ahora or timezone.now()
    lotes = list(Lote.objects.filter(estado__nombre=EstadoLote.ABIERTO).order_by("codigo"))
    abiertas = {a.lote_id: a for a in AsignacionTurno.objects.filter(lote__in=lotes, fin__isnull=True)}
    filas = []
    for lote in lotes:
        asignacion = abiertas.get(lote.pk)
        larga = asignacion is not None and ahora - asignacion.inicio > timedelta(hours=HORAS_TURNO_LARGO)
        filas.append({"lote": lote, "asignacion": asignacion, "larga": larga})
    return filas


# ---------- Reglas ----------

def _hora(momento):
    return timezone.localtime(momento).strftime("%H:%M")


def _validar_operador(operador, exigir_activo=True):
    """RN-12: solo una cuenta con rol Operador (y activa, si el turno empieza ahora) queda a cargo."""
    if operador.rol.nombre != Rol.OPERADOR:
        raise OperacionNoPermitida(
            f"{operador.nombre_completo} no tiene rol Operador: no puede quedar a cargo de un lote."
        )
    if exigir_activo and not operador.is_active:
        raise OperacionNoPermitida(f"La cuenta de {operador.nombre_completo} está inactiva.")


def _cerrar(asignacion, momento, motivo, por, request=None):
    """Cierra un turno abierto en `momento`, con su evento de lote y su auditoría."""
    # Un relevo o un cierre inmediatamente después del inicio puede caer en el mismo instante con un
    # reloj de poca resolución: el término se corre 1 µs para respetar «fin > inicio».
    momento = max(momento, asignacion.inicio + timedelta(microseconds=1))
    antes = instantanea(asignacion, ["fin", "motivo_cierre"])
    asignacion.fin = momento
    asignacion.motivo_cierre = MotivoCierreTurno.objects.get(nombre=motivo)
    asignacion.cerrada_por = por
    asignacion.save(update_fields=["fin", "motivo_cierre", "cerrada_por"])
    registrar_evento_lote(
        asignacion.lote, TipoEventoLote.FIN_TURNO,
        detalle=f"{asignacion.operador.nombre_completo} deja el lote ({motivo.lower()}); "
                f"a cargo desde las {_hora(asignacion.inicio)}",
        usuario=por, ocurrido_en=momento,
    )
    registrar(por, AccionAuditoria.CIERRE, "asignacion_turno", asignacion.pk,
              antes=antes, despues=instantanea(asignacion, ["fin", "motivo_cierre"]), request=request)
    return asignacion


def turno_que_se_cruza(operador, inicio, fin=None):
    """Un turno de `operador` que se cruza con [inicio, fin), o None. fin=None: turno sin término.

    RN-09 (D-15): un operador no está a cargo de dos lotes a la vez. La base de datos lo garantiza
    (ex_asignacion_operador_sin_solape); esta consulta permite avisarlo con un mensaje claro.
    """
    turnos = AsignacionTurno.objects.filter(operador=operador).filter(Q(fin__isnull=True) | Q(fin__gt=inicio))
    if fin is not None:
        turnos = turnos.filter(inicio__lt=fin)
    return turnos.first()


def iniciar_turno(lote, operador, por, request=None, ahora=None):
    """Deja a `operador` a cargo del lote desde ahora. Si otro operador lo tenía, lo releva.

    `por` es quien hace la acción: el propio operador, o un Supervisor/Administrador que lo asigna.
    """
    ahora = ahora or timezone.now()
    _validar_operador(operador)
    if por.pk != operador.pk and por.rol.nombre not in ROLES_SUPERVISION:
        raise OperacionNoPermitida("Solo puedes iniciar tu propio turno.")

    with transaction.atomic():
        # Bloquea la fila del lote: dos inicios simultáneos sobre el mismo lote se atienden de a uno.
        lote = Lote.objects.select_for_update(of=("self",)).get(pk=lote.pk)
        if not lote.abierto:
            raise OperacionNoPermitida(f"El lote {lote.codigo} está cerrado: no admite turnos nuevos.")
        actual = asignacion_abierta(lote)
        if actual is not None and actual.operador_id == operador.pk:
            raise OperacionNoPermitida(
                f"{operador.nombre_completo} ya está a cargo del lote {lote.codigo} desde las {_hora(actual.inicio)}."
            )
        otro = turno_que_se_cruza(operador, ahora)
        if otro is not None:
            raise OperacionNoPermitida(
                f"{operador.nombre_completo} ya está a cargo del lote {otro.lote.codigo} desde las "
                f"{_hora(otro.inicio)}: debe entregar ese turno antes de tomar otro lote."
            )
        if actual is not None:
            _cerrar(actual, ahora, MotivoCierreTurno.RELEVO, por, request)
            ahora = actual.fin  # el turno nuevo empieza justo donde terminó el anterior

        nueva = AsignacionTurno.objects.create(lote=lote, operador=operador, inicio=ahora, abierta_por=por)
        detalle = f"{operador.nombre_completo} queda a cargo"
        if actual is not None:
            detalle += f" (releva a {actual.operador.nombre_completo})"
        if por.pk != operador.pk:
            detalle += f"; asignado por {por.nombre_completo}"
        registrar_evento_lote(lote, TipoEventoLote.INICIO_TURNO, detalle=detalle, usuario=por, ocurrido_en=ahora)
        registrar(por, AccionAuditoria.CREACION, "asignacion_turno", nueva.pk,
                  despues=instantanea(nueva, CAMPOS_AUDITADOS), request=request)
    return nueva


def entregar_turno(asignacion, por, request=None, ahora=None):
    """El operador entrega su turno; un Supervisor o Administrador puede cerrar uno olvidado."""
    ahora = ahora or timezone.now()
    with transaction.atomic():
        asignacion = AsignacionTurno.objects.select_for_update(of=("self",)).get(pk=asignacion.pk)
        if not asignacion.abierta:
            raise OperacionNoPermitida("Ese turno ya estaba cerrado.")
        if por.pk == asignacion.operador_id:
            motivo = MotivoCierreTurno.ENTREGA
        elif por.rol.nombre in ROLES_SUPERVISION:
            motivo = MotivoCierreTurno.CIERRE_SUPERVISOR
        else:
            raise OperacionNoPermitida("Solo puedes entregar tu propio turno.")
        return _cerrar(asignacion, ahora, motivo, por, request)


def cerrar_por_cierre_de_lote(lote, por, momento, request=None):
    """Lo llama gestion.cerrar_lote(): el turno en curso termina cuando se cierra el lote."""
    actual = asignacion_abierta(lote)
    if actual is not None:
        _cerrar(actual, momento, MotivoCierreTurno.CIERRE_LOTE, por, request)


def cerrar_turnos_abiertos(operador, por, request=None):
    """Cierra los turnos en curso de `operador` (lo llama usuarios.gestion al desactivar su cuenta).

    Quedan con motivo «Cierre por supervisor», con su evento en la bitácora de cada lote y en la
    auditoría. Desde ese instante, las inspecciones de esos lotes quedan «Sin operador asignado».
    Devuelve cuántos turnos cerró.
    """
    abiertos = list(AsignacionTurno.objects.filter(operador=operador, fin__isnull=True))
    for asignacion in abiertos:
        entregar_turno(asignacion, por=por, request=request)
    return len(abiertos)


def registrar_turno_retroactivo(lote, operador, inicio, fin, por, request=None, ahora=None):
    """RF-27: registra un turno pasado que no se marcó y le atribuye las inspecciones SIN operador.

    Devuelve (asignación, cantidad de inspecciones atribuidas).
    """
    ahora = ahora or timezone.now()
    _validar_operador(operador, exigir_activo=False)  # pudo trabajar ese día y estar inactivo hoy
    if por.rol.nombre not in ROLES_SUPERVISION:
        raise OperacionNoPermitida("Solo un Supervisor o un Administrador registra turnos pasados.")
    if inicio >= fin:
        raise OperacionNoPermitida("El término debe ser posterior al inicio.")
    if fin > ahora:
        raise OperacionNoPermitida("Un turno retroactivo debe haber terminado: el término no puede ser futuro.")
    if inicio < lote.fecha_inicio:
        raise OperacionNoPermitida(
            f"El lote {lote.codigo} se abrió el {timezone.localtime(lote.fecha_inicio):%d-%m-%Y %H:%M}: "
            "el turno no puede empezar antes."
        )
    if lote.fecha_cierre is not None and fin > lote.fecha_cierre:
        raise OperacionNoPermitida(
            f"El lote {lote.codigo} se cerró el {timezone.localtime(lote.fecha_cierre):%d-%m-%Y %H:%M}: "
            "el turno no puede terminar después."
        )
    otro = turno_que_se_cruza(operador, inicio, fin)
    if otro is not None:
        raise OperacionNoPermitida(
            f"{operador.nombre_completo} ya estaba a cargo del lote {otro.lote.codigo} en parte de ese horario: "
            "un operador no está a cargo de dos lotes a la vez."
        )

    from inspecciones.atribucion import atribuir_inspecciones_sin_operador  # evita una importación circular

    with transaction.atomic():
        try:
            with transaction.atomic():  # savepoint: si choca con otro turno, se deshace solo este INSERT
                asignacion = AsignacionTurno.objects.create(
                    lote=lote, operador=operador, inicio=inicio, fin=fin, abierta_por=por, cerrada_por=por,
                    motivo_cierre=MotivoCierreTurno.objects.get(nombre=MotivoCierreTurno.RETROACTIVO),
                    regularizada=True,
                )
        except IntegrityError:
            raise OperacionNoPermitida(
                f"El lote {lote.codigo} ya tiene un operador a cargo en parte de ese horario. "
                "Revisa los turnos del lote y elige un horario libre."
            ) from None
        atribuidas = atribuir_inspecciones_sin_operador(asignacion)
        registrar_evento_lote(
            lote, TipoEventoLote.OBSERVACION,
            detalle=f"Turno registrado después: {operador.nombre_completo} a cargo de "
                    f"{timezone.localtime(inicio):%d-%m-%Y %H:%M} a {_hora(fin)} "
                    f"({atribuidas} inspecciones atribuidas)",
            usuario=por,
        )
        registrar(por, AccionAuditoria.CREACION, "asignacion_turno", asignacion.pk,
                  despues={**instantanea(asignacion, CAMPOS_AUDITADOS), "inspecciones_atribuidas": atribuidas},
                  request=request)
    return asignacion, atribuidas
