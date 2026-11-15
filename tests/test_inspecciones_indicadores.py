"""Pruebas de los indicadores del dashboard (módulo 12): tasas por receta, lote y turno, y comparación.

CU-06 y CU-07 · RF-16 y RF-17 · CP-15.
"""

from datetime import date
from decimal import Decimal

import pytest

from inspecciones.consultas import IndicadorService, formato_tasa, tasa_aprobacion
from recetas.models import Receta
from tests.datos_reportes import crear_inspeccion, crear_lote, crear_receta

# ---------- Reglas puras ----------


@pytest.mark.parametrize(("aprobadas", "rechazadas", "esperada"), [
    (3, 1, Decimal("75.0")),
    (2, 1, Decimal("66.7")),   # 66,666… se redondea a 66,7
    (1, 2, Decimal("33.3")),
    (5, 0, Decimal("100.0")),
    (0, 4, Decimal("0.0")),
    (1, 7, Decimal("12.5")),   # 12,5 exacto
    (0, 0, None),              # nada evaluado: no es 0 %, es «sin datos»
])
def test_tasa_aprobacion(aprobadas, rechazadas, esperada):
    assert tasa_aprobacion(aprobadas, rechazadas) == esperada


def test_formato_tasa_usa_coma_decimal_y_guion_si_no_hay_datos():
    assert formato_tasa(Decimal("66.7")) == "66,7 %"
    assert formato_tasa(Decimal("100.0")) == "100,0 %"
    assert formato_tasa(None) == "—"


# ---------- Con base de datos ----------

pytestmark = pytest.mark.django_db


@pytest.fixture
def escenario():
    """R-06 (170–190): lote L-001 con 3 aprobadas, 1 rechazada y 1 sin receta.
    R-08 (160–185): lote L-002 con 1 aprobada y 1 rechazada."""
    r06, r08 = crear_receta("R-06", 170, 190), crear_receta("R-08", 160, 185)
    lote1, batch1 = crear_lote("L-001", r06, "2026-11-10 07:00")
    lote2, batch2 = crear_lote("L-002", r08, "2026-11-11 15:00")
    for hora, angulo in (("08:00", 180), ("08:01", 181), ("08:02", 182), ("08:03", 150)):
        crear_inspeccion(batch1, angulo, f"2026-11-10 {hora}")
    crear_inspeccion(batch1, 180, "2026-11-10 08:04", con_receta=False)
    crear_inspeccion(batch2, 170, "2026-11-11 15:00")
    crear_inspeccion(batch2, 200, "2026-11-11 15:01")
    return {"r06": r06, "r08": r08, "lote1": lote1, "lote2": lote2}


def por_nombre(filas):
    return {f["nombre"]: f for f in filas}


def test_totales_globales(escenario):
    total = IndicadorService.totales()
    assert (total["total"], total["aprobadas"], total["rechazadas"], total["sin_receta"]) == (7, 4, 2, 1)
    assert total["evaluadas"] == 6                    # la sin receta no se cuenta
    assert total["tasa"] == Decimal("66.7")           # 4 de 6


def test_por_receta_cuenta_cada_estado_y_deja_sin_receta_al_final(escenario):
    filas = IndicadorService.por_receta()
    assert [f["nombre"] for f in filas] == ["R-06", "R-08", "Sin receta asociada"]
    r06 = por_nombre(filas)["R-06"]
    assert (r06["total"], r06["aprobadas"], r06["rechazadas"], r06["sin_receta"]) == (4, 3, 1, 0)
    assert r06["tasa"] == Decimal("75.0")
    assert por_nombre(filas)["R-08"]["tasa"] == Decimal("50.0")
    sin = por_nombre(filas)["Sin receta asociada"]
    assert (sin["total"], sin["sin_receta"], sin["tasa"]) == (1, 1, None)


def test_por_receta_calcula_el_angulo_promedio(escenario):
    r06 = por_nombre(IndicadorService.por_receta())["R-06"]
    assert r06["angulo_promedio"] == Decimal("173.25")      # (180+181+182+150)/4
    assert (r06["angulo_minimo"], r06["angulo_maximo"]) == (Decimal("150"), Decimal("182"))


def test_por_lote_va_del_mas_reciente_al_mas_antiguo(escenario):
    filas = IndicadorService.por_lote()
    assert [f["nombre"] for f in filas] == ["L-002", "L-001"]
    assert filas[0]["receta"] == "R-08"
    assert (filas[1]["total"], filas[1]["tasa"]) == (5, Decimal("75.0"))


def test_por_lote_respeta_el_limite(escenario):
    assert [f["nombre"] for f in IndicadorService.por_lote(limite=1)] == ["L-002"]


def test_por_turno_clasifica_por_la_hora_de_captura(escenario):
    filas = por_nombre(IndicadorService.por_turno())
    assert set(filas) == {"Mañana", "Tarde", "Noche"}
    assert filas["Mañana"]["total"] == 5               # 08:00 a 08:04
    assert filas["Tarde"]["total"] == 2                # 15:00 y 15:01
    assert filas["Noche"]["total"] == 0                # un turno sin inspecciones igual aparece
    assert filas["Noche"]["tasa"] is None
    assert filas["Mañana"]["tasa"] == Decimal("75.0")
    assert filas["Mañana"]["horario"] == "06:00–14:00"


def test_por_turno_el_turno_de_noche_cruza_la_medianoche():
    _, batch = crear_lote("L-N", crear_receta(), "2026-11-10 21:00")
    crear_inspeccion(batch, 180, "2026-11-10 23:30")     # noche, antes de medianoche
    crear_inspeccion(batch, 150, "2026-11-11 02:00")     # noche, después de medianoche
    crear_inspeccion(batch, 180, "2026-11-11 05:59")     # todavía noche
    crear_inspeccion(batch, 180, "2026-11-11 06:00")     # ya es mañana
    filas = por_nombre(IndicadorService.por_turno())
    assert filas["Noche"]["total"] == 3
    assert filas["Mañana"]["total"] == 1


def test_el_periodo_incluye_ambos_dias_extremos(escenario):
    solo_dia_10 = IndicadorService.totales(date(2026, 11, 10), date(2026, 11, 10))
    assert solo_dia_10["total"] == 5
    ambos = IndicadorService.totales(date(2026, 11, 10), date(2026, 11, 11))
    assert ambos["total"] == 7
    assert IndicadorService.totales(date(2026, 11, 12), None)["total"] == 0


def test_periodo_vacio_da_ceros_y_sin_tasa():
    total = IndicadorService.totales()
    assert (total["total"], total["tasa"], total["angulo_promedio"]) == (0, None, None)
    assert IndicadorService.por_receta() == []
    assert IndicadorService.por_lote() == []
    assert all(f["total"] == 0 for f in IndicadorService.por_turno())


def test_comparar_recetas_respeta_el_orden_pedido_y_trae_los_limites(escenario):
    filas = IndicadorService.comparar_recetas([escenario["r08"], escenario["r06"]])
    assert [f["nombre"] for f in filas] == ["R-08", "R-06"]
    assert filas[0]["limites"] == "160,00° – 185,00°"
    assert (filas[0]["tasa"], filas[1]["tasa"]) == (Decimal("50.0"), Decimal("75.0"))


def test_comparar_incluye_una_receta_sin_inspecciones_con_ceros(escenario):
    nueva = crear_receta("R-10", 175, 195)
    filas = por_nombre(IndicadorService.comparar_recetas([escenario["r06"], nueva]))
    assert (filas["R-10"]["total"], filas["R-10"]["tasa"], filas["R-10"]["angulo_promedio"]) == (0, None, None)


def test_comparar_respeta_el_periodo(escenario):
    filas = por_nombre(IndicadorService.comparar_recetas(
        Receta.objects.filter(codigo__in=["R-06", "R-08"]), date(2026, 11, 11), date(2026, 11, 11)
    ))
    assert filas["R-06"]["total"] == 0
    assert filas["R-08"]["total"] == 2


def test_las_consultas_de_indicadores_no_crecen_con_los_datos(escenario, django_assert_max_num_queries):
    # Una consulta por agrupación (más catálogos): no una por fila.
    with django_assert_max_num_queries(4):
        IndicadorService.por_receta()
    with django_assert_max_num_queries(4):
        IndicadorService.por_lote()
    with django_assert_max_num_queries(5):
        IndicadorService.por_turno()
