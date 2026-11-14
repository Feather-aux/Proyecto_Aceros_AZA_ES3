"""Pruebas del modelo Inspeccion (contrato K-8 del Plan ES3).

Cubre: RN-02 y CP-18 (copia de límites) · RN-04 y CP-11 (sin receta) · RN-05 (duplicados)
· RN-06 y CP-19 (no se borra un lote con inspecciones) · RF-07 (ángulo válido) · D-08 (token).

Las restricciones se prueban contra la base de datos real (PostgreSQL): así se demuestra
que se cumplen aunque alguien escriba sin pasar por Django.
"""

from datetime import datetime, timezone
from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError

from inspecciones.models import EstadoInspeccion, Inspeccion, TokenIngesta
from inspecciones.servicios_ingesta import calcular_estado
from inspecciones.servicios_tokens import crear_token
from produccion.models import Batch, Lote
from recetas.models import Receta

pytestmark = pytest.mark.django_db

CAPTURA = datetime(2026, 11, 14, 15, 0, tzinfo=timezone.utc)


@pytest.fixture
def receta():
    return Receta.objects.create(codigo="R-06", espesor_mm=Decimal(6), materialidad="SAE 1008",
                                 limite_min=Decimal(170), limite_max=Decimal(190))


@pytest.fixture
def batch(receta):
    lote = Lote.objects.create(codigo="L-001", receta=receta)
    return Batch.objects.create(lote=lote, codigo_externo="B-0001", timestamp_gatillo=CAPTURA)


def estado(nombre):
    return EstadoInspeccion.objects.get(nombre=nombre)


def crear_inspeccion(batch, receta=None, angulo="180.00", id_externo="I-1", **extra):
    """Crea una inspección copiando los límites de la receta (o sin límites si no hay receta)."""
    angulo = Decimal(angulo)
    limite_min = receta.limite_min if receta else None
    limite_max = receta.limite_max if receta else None
    datos = dict(
        batch=batch, id_externo=id_externo, angulo_grados=angulo, receta=receta,
        estado=estado(calcular_estado(angulo, limite_min, limite_max)),
        limite_min_aplicado=limite_min, limite_max_aplicado=limite_max,
        umbral_aplicado=Decimal("2.00"), capturada_en=CAPTURA,
    )
    datos.update(extra)
    return Inspeccion.objects.create(**datos)


# ---------- Creación y lectura ----------

def test_se_crea_una_inspeccion_con_su_copia_de_limites(batch, receta):
    insp = crear_inspeccion(batch, receta)
    insp.refresh_from_db()

    assert insp.estado.nombre == EstadoInspeccion.APROBADO
    assert insp.limite_min_aplicado == Decimal("170.00")
    assert insp.limite_max_aplicado == Decimal("190.00")
    assert insp.umbral_aplicado == Decimal("2.00")
    assert insp.lote == batch.lote
    assert insp.registrada_en is not None


def test_sin_receta_la_inspeccion_se_guarda_igual(batch):
    """CP-11 / RN-04: sin receta no se pierde la medición; el estado es Sin receta."""
    insp = crear_inspeccion(batch, receta=None)
    insp.refresh_from_db()

    assert insp.receta is None
    assert insp.limite_min_aplicado is None and insp.limite_max_aplicado is None
    assert insp.estado.nombre == EstadoInspeccion.SIN_RECETA


def test_se_normalizan_el_id_externo_y_el_estado_de_origen(batch, receta):
    insp = crear_inspeccion(batch, receta, id_externo="  I-7 ", estado_origen=" ok ")

    assert insp.id_externo == "I-7"
    assert insp.estado_origen == "OK"


def test_el_ultimo_resultado_sale_primero(batch, receta):
    """Orden por defecto: la captura más reciente primero (RF-11)."""
    crear_inspeccion(batch, receta, id_externo="I-1", capturada_en=datetime(2026, 11, 14, 15, 0, tzinfo=timezone.utc))
    nueva = crear_inspeccion(batch, receta, id_externo="I-2",
                             capturada_en=datetime(2026, 11, 14, 15, 1, tzinfo=timezone.utc))

    assert Inspeccion.objects.first() == nueva


# ---------- RN-02 / CP-18: la copia no cambia al editar la receta ----------

def test_editar_la_receta_no_cambia_las_inspecciones_antiguas(batch, receta):
    insp = crear_inspeccion(batch, receta, angulo="171.00")  # Aprobado con 170–190

    receta.limite_min = Decimal(175)  # con el límite nuevo, 171 quedaría rechazado
    receta.save()
    insp.refresh_from_db()

    assert insp.limite_min_aplicado == Decimal("170.00")
    assert insp.estado.nombre == EstadoInspeccion.APROBADO


# ---------- RN-05: duplicados ----------

def test_no_se_repite_el_id_externo_dentro_del_batch(batch, receta):
    crear_inspeccion(batch, receta, id_externo="I-1")

    with pytest.raises(IntegrityError), transaction.atomic():
        crear_inspeccion(batch, receta, id_externo="I-1")


def test_el_mismo_id_externo_puede_estar_en_otro_batch(batch, receta):
    otro = Batch.objects.create(lote=batch.lote, codigo_externo="B-0002", timestamp_gatillo=CAPTURA)
    crear_inspeccion(batch, receta, id_externo="I-1")

    crear_inspeccion(otro, receta, id_externo="I-1")

    assert Inspeccion.objects.filter(id_externo="I-1").count() == 2


# ---------- RF-07: restricciones CHECK en la base de datos ----------

@pytest.mark.parametrize("angulo", ["-0.01", "360.00", "400.00"])
def test_la_base_rechaza_un_angulo_fuera_de_rango(batch, angulo):
    with pytest.raises(IntegrityError), transaction.atomic():
        crear_inspeccion(batch, angulo=angulo, estado=estado(EstadoInspeccion.SIN_RECETA))


@pytest.mark.parametrize("angulo", ["0.00", "359.99"])
def test_los_bordes_validos_del_angulo_se_aceptan(batch, angulo):
    assert crear_inspeccion(batch, angulo=angulo).pk is not None


@pytest.mark.parametrize("limite_min, limite_max", [
    (Decimal(170), None),            # copia incompleta
    (None, Decimal(190)),
    (Decimal(190), Decimal(170)),    # mínimo mayor que máximo
    (Decimal(180), Decimal(180)),    # iguales
])
def test_la_base_rechaza_limites_aplicados_inconsistentes(batch, limite_min, limite_max):
    with pytest.raises(IntegrityError), transaction.atomic():
        crear_inspeccion(batch, limite_min_aplicado=limite_min, limite_max_aplicado=limite_max)


def test_la_base_rechaza_un_umbral_negativo(batch, receta):
    with pytest.raises(IntegrityError), transaction.atomic():
        crear_inspeccion(batch, receta, umbral_aplicado=Decimal("-1.00"))


# ---------- RN-06 / CP-19 y D-08: nada se borra si tiene inspecciones ----------

def test_no_se_puede_borrar_un_lote_con_inspecciones(batch, receta):
    crear_inspeccion(batch, receta)

    with pytest.raises(ProtectedError):
        batch.lote.delete()

    assert Lote.objects.filter(pk=batch.lote.pk).exists()


def test_no_se_puede_borrar_un_batch_con_inspecciones(batch, receta):
    crear_inspeccion(batch, receta)

    with pytest.raises(ProtectedError):
        batch.delete()


def test_no_se_puede_borrar_una_receta_con_inspecciones(receta):
    """La receta se deshabilita, nunca se borra (RN-03)."""
    otro_lote_receta = Receta.objects.create(codigo="R-08", espesor_mm=Decimal(8), materialidad="SAE 1010",
                                             limite_min=Decimal(160), limite_max=Decimal(200))
    lote = Lote.objects.create(codigo="L-002", receta=otro_lote_receta)
    batch = Batch.objects.create(lote=lote, codigo_externo="B-1", timestamp_gatillo=CAPTURA)
    crear_inspeccion(batch, receta)  # la inspección apunta a R-06, el lote a R-08

    with pytest.raises(ProtectedError):
        Receta.objects.filter(pk=receta.pk).delete()


def test_la_inspeccion_guarda_el_token_que_la_envio(batch, receta):
    """D-08: si un token se filtra, se encuentran sus inspecciones."""
    token, _secreto = crear_token("Simulador planta")
    crear_inspeccion(batch, receta, token_ingesta=token)

    assert token.inspecciones.count() == 1
    with pytest.raises(ProtectedError):
        TokenIngesta.objects.filter(pk=token.pk).delete()  # ni siquiera el borrado masivo


# ---------- Rendimiento: el manager trae todo en una consulta ----------

def test_leer_una_inspeccion_con_sus_relaciones_hace_una_sola_consulta(batch, receta, django_assert_num_queries):
    crear_inspeccion(batch, receta)

    with django_assert_num_queries(1):
        insp = Inspeccion.objects.first()
        _ = (insp.estado.nombre, insp.receta.codigo, insp.batch.codigo_externo, insp.lote.codigo)
