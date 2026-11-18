"""Turnos: el horario de planta y el turno real de cada operador.

- turno_actual(): el horario de planta (tabla `turno`: Mañana 06-14, Tarde 14-22, Noche 22-06,
  supuesto académico) al que pertenece un momento.
- turno_en_curso() y solo_lo_propio(): el turno real del operador (SC-01, AsignacionTurno), que
  define qué ve un Operador en el historial y en las alertas (D-16).
"""

from datetime import timedelta

from django.utils import timezone

from produccion.models import AsignacionTurno, Turno
from usuarios.permisos import es_operador


def turno_actual(ahora=None):
    """Devuelve (nombre, inicio, fin) del turno al que pertenece `ahora` (hora de Santiago)."""
    local = timezone.localtime(ahora or timezone.now())
    turno = Turno.de_la_hora(local)
    inicio = local.replace(hour=turno.hora_inicio.hour, minute=turno.hora_inicio.minute, second=0, microsecond=0)
    if inicio > local:  # madrugada: el turno de noche empezó ayer
        inicio -= timedelta(days=1)
    fin = inicio.replace(hour=turno.hora_fin.hour, minute=turno.hora_fin.minute)
    if fin <= inicio:  # el turno cruza la medianoche
        fin += timedelta(days=1)
    return turno.nombre, inicio, fin


def turno_en_curso(usuario):
    """El turno abierto de `usuario` (SC-01), o None. Por D-15, a lo más tiene uno."""
    return AsignacionTurno.objects.filter(operador=usuario, fin__isnull=True).select_related("lote").first()


def solo_lo_propio(consulta, usuario, campo="asignacion"):
    """D-16 · ES2 §6.2 («Operador: su turno») · HU05 · RF-23.

    Un Operador ve solo lo atribuido a él en su turno en curso; sin turno en curso, nada.
    Supervisor y Administrador ven todo («Sí (completo)»). `campo` es el camino hasta el turno:
    "asignacion" para inspecciones, "inspeccion__asignacion" para alertas.
    """
    if not es_operador(usuario):
        return consulta
    turno = turno_en_curso(usuario)
    if turno is None:
        return consulta.none()
    return consulta.filter(**{campo: turno})
