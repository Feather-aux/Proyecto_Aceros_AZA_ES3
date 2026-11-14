"""Pruebas de los modelos del módulo recetas.

Cubre: RF-09 · RN-01 · RN-03 (base de datos) · CP-17.
El catálogo estado_receta lo carga la migración 0002_datos_iniciales.
"""

from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError

from recetas.models import EstadoReceta, Receta

pytestmark = pytest.mark.django_db


def crear_receta(codigo="R-06", limite_min="170", limite_max="190", **extra):
    """Ayudante: crea una receta válida; cada prueba cambia solo lo que le interesa."""
    datos = {"espesor_mm": Decimal(6), "materialidad": "SAE 1008"} | extra
    return Receta.objects.create(
        codigo=codigo, limite_min=Decimal(limite_min), limite_max=Decimal(limite_max), **datos
    )


# ---------- Catálogo ----------

def test_el_catalogo_inicial_coincide_con_las_constantes():
    estados = set(EstadoReceta.objects.values_list("nombre", flat=True))
    assert estados == {EstadoReceta.HABILITADA, EstadoReceta.DESHABILITADA}


def test_no_se_borra_un_estado_en_uso():
    receta = crear_receta()
    with pytest.raises(ProtectedError):
        receta.estado.delete()


# ---------- Creación y normalización ----------

def test_una_receta_nueva_queda_habilitada():
    receta = crear_receta()
    assert receta.estado.nombre == EstadoReceta.HABILITADA
    assert receta.habilitada


def test_deshabilitar_cambia_la_propiedad_habilitada():
    receta = crear_receta()
    receta.estado = EstadoReceta.objects.get(nombre=EstadoReceta.DESHABILITADA)
    receta.save()
    assert not Receta.objects.get(pk=receta.pk).habilitada


def test_el_codigo_y_la_materialidad_se_normalizan():
    receta = crear_receta(codigo="  r-06 ", materialidad="  sae   1008 ")
    assert receta.codigo == "R-06"
    assert receta.materialidad == "SAE 1008"


def test_no_se_repite_un_codigo_aunque_cambien_las_mayusculas():
    crear_receta(codigo="R-06")
    with pytest.raises(IntegrityError), transaction.atomic():
        crear_receta(codigo="r-06")


def test_texto_de_la_receta():
    assert str(crear_receta(espesor_mm=Decimal("5.5"))) == "R-06 · 5,50 mm SAE 1008"


# ---------- RN-01 y rangos: restricciones CHECK en la base de datos (CP-17) ----------

@pytest.mark.parametrize("limite_min, limite_max", [
    ("190", "170"),  # mínimo mayor que el máximo
    ("180", "180"),  # iguales: RN-01 exige "estrictamente menor"
    ("-1", "10"),    # ángulo negativo
    ("350", "361"),  # sobre 360°
    ("350", "360"),  # 360° es la misma posición que 0°: la inspección no lo acepta
])
def test_la_base_de_datos_rechaza_limites_invalidos(limite_min, limite_max):
    with pytest.raises(IntegrityError), transaction.atomic():
        crear_receta(limite_min=limite_min, limite_max=limite_max)


def test_los_bordes_0_y_359_99_son_validos():
    receta = crear_receta(limite_min="0", limite_max="359.99")
    assert (receta.limite_min, receta.limite_max) == (0, Decimal("359.99"))


@pytest.mark.parametrize("espesor", ["0", "-5.5"])
def test_la_base_de_datos_rechaza_un_espesor_no_positivo(espesor):
    with pytest.raises(IntegrityError), transaction.atomic():
        crear_receta(espesor_mm=Decimal(espesor))


def test_el_check_protege_incluso_una_escritura_directa():
    """update() no pasa por save() ni por formularios: solo la base de datos lo detiene."""
    receta = crear_receta(limite_min="170", limite_max="190")
    with pytest.raises(IntegrityError), transaction.atomic():
        Receta.objects.filter(pk=receta.pk).update(limite_min=Decimal(200))


def test_full_clean_entrega_el_mensaje_en_espanol():
    """La validación de Django usa el mismo CHECK; el formulario mostrará este texto."""
    receta = Receta(codigo="R-09", espesor_mm=Decimal(9), materialidad="SAE 1010",
                    limite_min=Decimal(190), limite_max=Decimal(170),
                    estado=EstadoReceta.objects.get(nombre=EstadoReceta.HABILITADA))
    with pytest.raises(ValidationError) as error:
        receta.full_clean()
    assert "El límite mínimo debe ser menor que el límite máximo." in error.value.messages


# ---------- Consultas ----------

def test_leer_el_estado_no_hace_consultas_extra(django_assert_num_queries):
    for codigo in ["R-05", "R-06", "R-08"]:
        crear_receta(codigo=codigo)
    with django_assert_num_queries(1):
        assert all(receta.habilitada for receta in Receta.objects.all())
