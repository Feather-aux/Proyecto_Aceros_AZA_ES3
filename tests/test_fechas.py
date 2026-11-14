"""Pruebas del filtro por días (aceros_aza/fechas.py), usado por el historial y la auditoría.

Cubre: RF-14 · RF-20 · RNF-05 (el filtro debe poder usar el índice de la columna).
"""

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from aceros_aza.fechas import filtro_por_dias, inicio_del_dia
from auditoria.forms import FiltroAuditoria
from auditoria.models import EventoAuditoria
from monitoreo import selectores
from tests.datos_monitoreo import crear_inspeccion, crear_lote

SANTIAGO = ZoneInfo("America/Santiago")


def test_el_dia_empieza_a_medianoche_en_santiago():
    assert inicio_del_dia(date(2026, 11, 14)) == datetime(2026, 11, 14, 0, 0, tzinfo=SANTIAGO)


def test_hasta_incluye_el_dia_completo():
    condiciones = filtro_por_dias("capturada_en", date(2026, 11, 10), date(2026, 11, 12))
    assert condiciones == {
        "capturada_en__gte": datetime(2026, 11, 10, tzinfo=SANTIAGO),
        "capturada_en__lt": datetime(2026, 11, 13, tzinfo=SANTIAGO),  # el 12 entra completo
    }


def test_sin_fechas_no_filtra():
    assert filtro_por_dias("capturada_en") == {}


@pytest.mark.django_db
def test_los_bordes_del_dia_en_el_historial():
    _, batch = crear_lote()
    dentro = crear_inspeccion(batch, 180)
    fuera = crear_inspeccion(batch, 181)
    type(dentro).objects.filter(pk=dentro.pk).update(capturada_en=datetime(2026, 11, 12, 23, 59, 59, tzinfo=SANTIAGO))
    type(fuera).objects.filter(pk=fuera.pk).update(capturada_en=datetime(2026, 11, 13, 0, 0, tzinfo=SANTIAGO))
    ids = list(selectores.historial(desde=date(2026, 11, 12), hasta=date(2026, 11, 12)).values_list("pk", flat=True))
    assert ids == [dentro.pk]


@pytest.mark.django_db
def test_el_historial_compara_la_columna_sin_convertirla():
    """Si el SQL convierte la columna a fecha (AT TIME ZONE ... ::date), el índice no se puede usar."""
    sql = str(selectores.historial(desde=date(2026, 11, 1), hasta=date(2026, 11, 30)).query)
    assert '"inspeccion"."capturada_en" >=' in sql
    assert '"inspeccion"."capturada_en" <' in sql
    assert "AT TIME ZONE" not in sql


@pytest.mark.django_db
def test_la_auditoria_compara_la_columna_sin_convertirla():
    filtro = FiltroAuditoria({"desde": "2026-11-01", "hasta": "2026-11-30"})
    assert filtro.is_valid()
    sql = str(filtro.filtrar(EventoAuditoria.objects.all()).query)
    assert '"evento_auditoria"."ocurrido_en" >=' in sql
    assert "AT TIME ZONE" not in sql
