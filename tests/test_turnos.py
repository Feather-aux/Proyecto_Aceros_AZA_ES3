"""Pruebas del cálculo de turno (supuesto: 3 turnos de 8 h en hora de Santiago, tabla turno)."""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from monitoreo.turnos import turno_actual

pytestmark = pytest.mark.django_db  # los turnos se leen de la tabla turno

SCL = ZoneInfo("America/Santiago")


@pytest.mark.parametrize("hora,nombre,inicio_h", [
    (6, "Mañana", 6), (13, "Mañana", 6), (14, "Tarde", 14), (21, "Tarde", 14), (22, "Noche", 22), (23, "Noche", 22),
])
def test_turno_del_dia(hora, nombre, inicio_h):
    n, inicio, fin = turno_actual(datetime(2026, 10, 15, hora, 30, tzinfo=SCL))
    assert n == nombre
    assert inicio.hour == inicio_h and inicio.day == 15
    assert (fin - inicio).total_seconds() == 8 * 3600


def test_madrugada_pertenece_al_turno_de_noche_de_ayer():
    n, inicio, fin = turno_actual(datetime(2026, 10, 16, 3, 0, tzinfo=SCL))
    assert n == "Noche"
    assert (inicio.day, inicio.hour) == (15, 22)
    assert (fin.day, fin.hour) == (16, 6)
