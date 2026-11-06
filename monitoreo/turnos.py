"""Turnos operativos.

SUPUESTO ACADÉMICO por validar con la contraparte: 3 turnos de 8 horas
(Mañana 06–14, Tarde 14–22, Noche 22–06). Es coherente con los ~480 registros
por turno de la ES1 (1 batch por minuto).
"""

from datetime import timedelta

from django.utils import timezone

DURACION_HORAS = 8


def turno_actual(ahora=None):
    """Devuelve (nombre, inicio, fin) del turno al que pertenece `ahora` (hora de Santiago)."""
    local = timezone.localtime(ahora or timezone.now())
    base = local.replace(minute=0, second=0, microsecond=0)
    hora = local.hour
    if 6 <= hora < 14:
        nombre, inicio = "Mañana", base.replace(hour=6)
    elif 14 <= hora < 22:
        nombre, inicio = "Tarde", base.replace(hour=14)
    else:
        nombre, inicio = "Noche", base.replace(hour=22)
        if hora < 6:  # madrugada: el turno de noche empezó ayer
            inicio -= timedelta(days=1)
    return nombre, inicio, inicio + timedelta(hours=DURACION_HORAS)
