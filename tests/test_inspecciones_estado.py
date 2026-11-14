"""Pruebas del catálogo de estados y del cálculo de estado de una inspección.

Cubre: RF-08 · RN-04 · base de CP-09 (aprobado/rechazado) y CP-11 (sin receta).
El catálogo lo carga la migración 0002_datos_iniciales, que pytest-django
ejecuta al crear la base de datos de prueba.
"""

from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction

from inspecciones.models import EstadoInspeccion
from inspecciones.servicios_ingesta import calcular_estado

# Límites de ejemplo: los de la receta "Alambrón 6 mm" del prototipo de la ES2.
MIN = Decimal("170.00")
MAX = Decimal("190.00")


# ---------- Catálogo (usa la base de datos) ----------

@pytest.mark.django_db
def test_el_catalogo_inicial_coincide_con_las_constantes():
    """La migración de datos y las constantes del modelo deben decir lo mismo."""
    estados = set(EstadoInspeccion.objects.values_list("nombre", flat=True))

    assert estados == {EstadoInspeccion.APROBADO, EstadoInspeccion.RECHAZADO, EstadoInspeccion.SIN_RECETA}


@pytest.mark.django_db
def test_no_se_puede_repetir_el_nombre_de_un_estado():
    with pytest.raises(IntegrityError), transaction.atomic():
        EstadoInspeccion.objects.create(nombre=EstadoInspeccion.APROBADO)


# ---------- calcular_estado (función pura: sin base de datos) ----------

@pytest.mark.parametrize("angulo, esperado", [
    ("180.00", EstadoInspeccion.APROBADO),    # al centro del rango
    ("170.00", EstadoInspeccion.APROBADO),    # borde mínimo: cuenta como dentro
    ("190.00", EstadoInspeccion.APROBADO),    # borde máximo: cuenta como dentro
    ("169.99", EstadoInspeccion.RECHAZADO),   # una centésima bajo el mínimo
    ("190.01", EstadoInspeccion.RECHAZADO),   # una centésima sobre el máximo
    ("0.00", EstadoInspeccion.RECHAZADO),
    ("359.99", EstadoInspeccion.RECHAZADO),
])
def test_calcular_estado_con_receta(angulo, esperado):
    """CP-09: el estado depende de si el ángulo cae dentro de [mínimo, máximo]."""
    assert calcular_estado(Decimal(angulo), MIN, MAX) == esperado


@pytest.mark.parametrize("limite_min, limite_max", [
    (None, None),   # no hay receta habilitada
    (MIN, None),    # datos incompletos: no se puede evaluar
    (None, MAX),
])
def test_sin_limites_el_estado_es_sin_receta(limite_min, limite_max):
    """CP-11 / RN-04: sin receta aplicable el estado es Sin receta, nunca vacío."""
    assert calcular_estado(Decimal("180.00"), limite_min, limite_max) == EstadoInspeccion.SIN_RECETA


def test_sin_receta_no_depende_del_angulo():
    """Un ángulo que estaría fuera de rango igual queda Sin receta si no hay límites."""
    assert calcular_estado(Decimal("5.00")) == EstadoInspeccion.SIN_RECETA


def test_los_estados_calculados_existen_en_el_catalogo():
    """Lo que devuelve calcular_estado siempre es uno de los tres nombres del catálogo."""
    posibles = {EstadoInspeccion.APROBADO, EstadoInspeccion.RECHAZADO, EstadoInspeccion.SIN_RECETA}
    resultados = {
        calcular_estado(Decimal("180"), MIN, MAX),
        calcular_estado(Decimal("100"), MIN, MAX),
        calcular_estado(Decimal("180")),
    }

    assert resultados == posibles
