"""Pruebas de los modelos y servicios del módulo de producción.

Cubre: RF-10 · RF-15 · RN-03 · RN-05 · RN-06 (base de datos y servicios) · CP-19 (base).
Los catálogos (turnos, estados de lote y tipos de evento) los carga la migración 0002_datos_iniciales.
"""

from datetime import datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.utils import timezone

from produccion.models import Batch, EstadoLote, EventoLote, Lote, TipoEventoLote, Turno
from produccion.servicios import LoteCerrado, obtener_o_crear_batch, registrar_evento_lote
from recetas.models import Receta
from usuarios.models import Usuario

pytestmark = pytest.mark.django_db

SANTIAGO = ZoneInfo("America/Santiago")


def a_las(hora, minuto=0):
    """Una fecha fija a esa hora de Santiago (así la prueba no depende de cuándo se ejecuta)."""
    return datetime(2026, 11, 11, hora, minuto, tzinfo=SANTIAGO)


def crear_receta(codigo="R-06"):
    return Receta.objects.create(codigo=codigo, espesor_mm=Decimal(6), materialidad="SAE 1008",
                                 limite_min=Decimal(170), limite_max=Decimal(190))


def crear_lote(codigo="L-001", receta=None, **extra):
    return Lote.objects.create(codigo=codigo, receta=receta or crear_receta(), **extra)


def cerrado():
    return EstadoLote.objects.get(nombre=EstadoLote.CERRADO)


# ---------- Catálogos ----------

def test_los_catalogos_iniciales_coinciden_con_las_constantes():
    assert set(EstadoLote.objects.values_list("nombre", flat=True)) == {EstadoLote.ABIERTO, EstadoLote.CERRADO}
    assert set(TipoEventoLote.objects.values_list("nombre", flat=True)) == {
        TipoEventoLote.APERTURA, TipoEventoLote.CIERRE, TipoEventoLote.OBSERVACION,
        TipoEventoLote.INICIO_TURNO, TipoEventoLote.FIN_TURNO}
    assert set(Turno.objects.values_list("nombre", flat=True)) == {Turno.MANANA, Turno.TARDE, Turno.NOCHE}


@pytest.mark.parametrize("hora, minuto, esperado", [
    (6, 0, Turno.MANANA),    # el inicio pertenece al turno
    (13, 59, Turno.MANANA),
    (14, 0, Turno.TARDE),    # el término pertenece al turno siguiente
    (21, 59, Turno.TARDE),
    (22, 0, Turno.NOCHE),
    (0, 30, Turno.NOCHE),    # el turno de noche cruza la medianoche
    (5, 59, Turno.NOCHE),
])
def test_cada_hora_pertenece_a_un_solo_turno(hora, minuto, esperado):
    assert Turno.de_la_hora(a_las(hora, minuto)).nombre == esperado


def test_el_turno_usa_la_hora_de_santiago():
    """08:00 UTC son las 05:00 en Santiago (verano, UTC-3): turno Noche, no Mañana."""
    assert Turno.de_la_hora(datetime(2026, 11, 11, 8, 0, tzinfo=ZoneInfo("UTC"))).nombre == Turno.NOCHE


def test_un_turno_no_puede_empezar_y_terminar_a_la_misma_hora():
    with pytest.raises(IntegrityError), transaction.atomic():
        Turno.objects.create(nombre="Extra", hora_inicio=time(8), hora_fin=time(8))


# ---------- Lote ----------

def test_un_lote_nuevo_queda_abierto_y_con_el_turno_de_su_inicio():
    lote = crear_lote(codigo="  l-001 ", fecha_inicio=a_las(15))
    assert lote.codigo == "L-001"
    assert lote.abierto
    assert lote.turno.nombre == Turno.TARDE
    assert lote.usuario is None  # el operador a cargo es opcional


def test_un_lote_sin_receta_no_se_guarda():
    """RF-10 y N-08: la receta es obligatoria (NOT NULL en la base de datos)."""
    with pytest.raises(IntegrityError), transaction.atomic():
        Lote.objects.create(codigo="L-SIN")


def test_no_se_repite_el_codigo_de_un_lote():
    crear_lote(codigo="L-001")
    with pytest.raises(IntegrityError), transaction.atomic():
        crear_lote(codigo="l-001", receta=Receta.objects.get())


def test_la_fecha_de_cierre_no_puede_ser_anterior_al_inicio():
    lote = crear_lote(fecha_inicio=a_las(10))
    lote.fecha_cierre = a_las(9)
    with pytest.raises(IntegrityError), transaction.atomic():
        lote.save()


def test_un_lote_se_puede_cerrar():
    lote = crear_lote(fecha_inicio=a_las(10))
    lote.estado, lote.fecha_cierre = cerrado(), a_las(10)  # cerrar en el mismo instante es válido
    lote.save()
    assert not Lote.objects.get(pk=lote.pk).abierto


def test_una_receta_con_lotes_no_se_puede_borrar():
    """RN-03: el lote conserva la receta con que se creó."""
    lote = crear_lote()
    with pytest.raises(ProtectedError):
        lote.receta.delete()


def test_un_lote_con_batches_no_se_puede_borrar():
    """Base de RN-06 y CP-19: la inspección de Tomás también apuntará al batch con PROTECT."""
    lote = crear_lote()
    Batch.objects.create(lote=lote, codigo_externo="B-001", timestamp_gatillo=a_las(10))
    with pytest.raises(ProtectedError):
        lote.delete()


# ---------- Batch ----------

def test_no_se_repite_un_batch_dentro_del_mismo_lote():
    lote = crear_lote()
    Batch.objects.create(lote=lote, codigo_externo="B-001", timestamp_gatillo=a_las(10))
    with pytest.raises(IntegrityError), transaction.atomic():
        Batch.objects.create(lote=lote, codigo_externo=" B-001 ", timestamp_gatillo=a_las(10, 1))


def test_el_mismo_codigo_de_batch_sirve_en_otro_lote():
    receta = crear_receta()
    for codigo in ["L-001", "L-002"]:
        Batch.objects.create(lote=crear_lote(codigo, receta), codigo_externo="B-001", timestamp_gatillo=a_las(10))
    assert Batch.objects.filter(codigo_externo="B-001").count() == 2


# ---------- Servicios (contrato K-5) ----------

def test_registrar_evento_lote():
    lote = crear_lote()
    admin = Usuario.objects.create_user("admin@aza.cl", None, nombre_completo="Admin")
    evento = registrar_evento_lote(lote, TipoEventoLote.OBSERVACION, "Cambio de rodillo", usuario=admin)
    assert evento.tipo.nombre == TipoEventoLote.OBSERVACION
    assert (evento.detalle, evento.usuario) == ("Cambio de rodillo", admin)
    assert list(lote.eventos.all()) == [evento]


def test_un_evento_del_sistema_no_tiene_usuario():
    evento = registrar_evento_lote(crear_lote(), TipoEventoLote.APERTURA)
    assert evento.usuario is None


def test_un_tipo_de_evento_desconocido_falla():
    with pytest.raises(TipoEventoLote.DoesNotExist):
        registrar_evento_lote(crear_lote(), "Inventado")


def test_los_eventos_se_leen_en_orden_cronologico():
    lote = crear_lote()
    ahora = timezone.now()
    tarde = registrar_evento_lote(lote, TipoEventoLote.CIERRE)
    tarde.ocurrido_en = ahora + timedelta(hours=1)
    tarde.save()
    temprano = registrar_evento_lote(lote, TipoEventoLote.APERTURA)
    assert list(lote.eventos.all()) == [temprano, tarde]
    assert EventoLote.objects.count() == 2


def test_obtener_o_crear_batch_reutiliza_el_batch_de_un_reintento():
    lote = crear_lote()
    primero = obtener_o_crear_batch(lote, "B-001", a_las(10))
    reintento = obtener_o_crear_batch(lote, " B-001", a_las(10, 5))
    assert primero == reintento
    assert reintento.timestamp_gatillo == a_las(10)  # se conserva el momento original
    assert Batch.objects.count() == 1


def test_un_lote_cerrado_no_admite_batches_nuevos():
    """RN-06: un lote cerrado no admite nuevas inspecciones."""
    lote = crear_lote(fecha_inicio=a_las(8))
    lote.estado, lote.fecha_cierre = cerrado(), a_las(9)
    lote.save()
    with pytest.raises(LoteCerrado):
        obtener_o_crear_batch(lote, "B-001", a_las(10))
    assert not Batch.objects.exists()


# ---------- Consultas ----------

def test_listar_lotes_no_hace_consultas_extra(django_assert_num_queries):
    receta = crear_receta()
    for codigo in ["L-001", "L-002", "L-003"]:
        crear_lote(codigo, receta)
    with django_assert_num_queries(1):
        filas = [(lote.codigo, lote.receta.habilitada, lote.estado.nombre, lote.turno.nombre)
                 for lote in Lote.objects.all()]
    assert len(filas) == 3
