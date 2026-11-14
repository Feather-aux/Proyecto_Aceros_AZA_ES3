"""Turno operativo en curso, con su inicio y su fin.

Los turnos viven en la tabla `turno` de producción (Mañana 06-14, Tarde 14-22, Noche 22-06,
supuesto académico). Aquí solo se calcula el rango de fechas del turno al que pertenece un momento.
"""

from datetime import timedelta

from django.utils import timezone

from produccion.models import Turno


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
