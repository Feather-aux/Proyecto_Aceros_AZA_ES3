"""Pruebas de las reglas puras de alertas (sin base de datos).

Cubre CP-10 (alerta crítica por rechazo) y CP-12 (alerta por cercanía, umbral configurable).
"""

from decimal import Decimal

import pytest

from inspecciones.servicios_ingesta import calcular_estado
from alertas.reglas import (
    ADVERTENCIA,
    APROBADO,
    CRITICA,
    RECHAZADO,
    SIN_RECETA,
    formato_grados,
    severidad_alerta,
    validar_umbral,
)

LIM = (170, 190)  # límites de la receta de ejemplo


def sev(estado, angulo, umbral=2):
    return severidad_alerta(estado, angulo, LIM[0], LIM[1], umbral)


def test_rechazado_es_critica():  # CP-10
    assert sev(RECHAZADO, 195) == CRITICA


def test_aprobado_lejos_del_limite_no_alerta():
    assert sev(APROBADO, 180) is None


@pytest.mark.parametrize("angulo", [171, 172, 188, 189, 170, 190])
def test_aprobado_cerca_del_limite_es_advertencia(angulo):  # CP-12
    assert sev(APROBADO, angulo) == ADVERTENCIA


def test_justo_fuera_del_umbral_no_alerta():
    assert sev(APROBADO, Decimal("172.01")) is None


def test_umbral_cero_desactiva_alertas_preventivas():
    assert sev(APROBADO, 170, umbral=0) is None


def test_sin_receta_no_genera_alerta():
    assert severidad_alerta(SIN_RECETA, 183, None, None, None) is None


def test_umbral_mayor_amplia_la_zona_de_alerta():
    assert sev(APROBADO, 175, umbral=2) is None
    assert sev(APROBADO, 175, umbral=5) == ADVERTENCIA


def test_formato_grados_usa_coma():
    assert formato_grados(183.4) == "183,40°"
    assert formato_grados(Decimal("170")) == "170,00°"


@pytest.mark.parametrize("entrada,esperado", [("2", "2.00"), ("2,5", "2.50"), (0, "0.00"), ("10", "10.00")])
def test_umbral_valido(entrada, esperado):
    assert validar_umbral(entrada) == Decimal(esperado)


@pytest.mark.parametrize("entrada", ["abc", "-1", "10.01", "NaN", "", None])
def test_umbral_invalido(entrada):
    with pytest.raises(ValueError):
        validar_umbral(entrada)


# ---------- Integración con calcular_estado() de inspecciones ----------

@pytest.mark.parametrize("angulo, esperada", [
    ("195.00", CRITICA),      # rechazado
    ("189.00", ADVERTENCIA),  # aprobado, a 1° del límite
    ("170.00", ADVERTENCIA),  # borde inclusivo: aprobado y pegado al límite
    ("180.00", None),         # aprobado, lejos de los límites
])
def test_el_estado_calculado_alimenta_las_alertas(angulo, esperada):
    angulo = Decimal(angulo)
    estado = calcular_estado(angulo, Decimal("170"), Decimal("190"))
    assert severidad_alerta(estado, angulo, 170, 190, Decimal("2")) == esperada


def test_inspeccion_sin_limites_no_genera_alerta():
    estado = calcular_estado(Decimal("183"))
    assert estado == SIN_RECETA
    assert severidad_alerta(estado, Decimal("183"), None, None, None) is None
