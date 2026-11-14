"""Pruebas de registrar_inspeccion(): la regla de negocio de la ingesta (CU-13).

Cubre: CP-05 (registro válido) · CP-09 (aprobado/rechazado) · CP-11 (sin receta) · RN-02 (copia)
· RN-05 (duplicado) · RN-06 (lote cerrado) · D-08 (token) · atomicidad de la transacción
· CP-10 y CP-12 (alertas generadas por la ingesta, contrato K-6 con Miguel).
La API HTTP (201/400/401/409) se prueba en el paso siguiente.
"""

from datetime import UTC, datetime
from decimal import Decimal
from unittest import mock

import pytest

from alertas.models import Alerta, ParametroSistema, SeveridadAlerta
from alertas.servicios import CLAVE_UMBRAL
from inspecciones import servicios_ingesta
from inspecciones.models import EstadoInspeccion, Inspeccion
from inspecciones.servicios_ingesta import (
    InspeccionDuplicada,
    LoteCerrado,
    LoteInexistente,
    registrar_inspeccion,
)
from inspecciones.servicios_tokens import crear_token
from produccion.models import Batch, EstadoLote, Lote
from recetas.models import EstadoReceta, Receta

pytestmark = pytest.mark.django_db

CAPTURA = datetime(2026, 11, 14, 15, 0, tzinfo=UTC)
UMBRAL_INICIAL = Decimal("2.00")  # lo carga la migración alertas/0004_umbral_inicial


@pytest.fixture
def receta():
    return Receta.objects.create(codigo="R-06", espesor_mm=Decimal(6), materialidad="SAE 1008",
                                 limite_min=Decimal(170), limite_max=Decimal(190))


@pytest.fixture
def lote(receta):
    return Lote.objects.create(codigo="L-001", receta=receta)


def registrar(angulo="180.00", id_externo="I-1", codigo_batch="B-0001", codigo_lote="L-001", **extra):
    return registrar_inspeccion(codigo_lote=codigo_lote, codigo_batch=codigo_batch, id_externo=id_externo,
                                angulo_grados=Decimal(angulo), capturada_en=CAPTURA, **extra)


def deshabilitar(receta):
    receta.estado = EstadoReceta.objects.get(nombre=EstadoReceta.DESHABILITADA)
    receta.save()


# ---------- CP-05 / CP-09: registro válido ----------

@pytest.mark.parametrize("angulo, esperado", [
    ("180.00", EstadoInspeccion.APROBADO),
    ("170.00", EstadoInspeccion.APROBADO),   # borde inclusivo
    ("169.99", EstadoInspeccion.RECHAZADO),
    ("200.00", EstadoInspeccion.RECHAZADO),
])
def test_registra_la_inspeccion_con_el_estado_calculado(lote, angulo, esperado):
    resultado = registrar(angulo=angulo)

    assert resultado.inspeccion.pk is not None
    assert resultado.inspeccion.estado.nombre == esperado


def test_copia_los_limites_de_la_receta_y_el_umbral(lote, receta):
    """RN-02: la inspección guarda los valores vigentes al capturar."""
    insp = registrar().inspeccion

    assert insp.receta == receta
    assert insp.limite_min_aplicado == Decimal("170.00")
    assert insp.limite_max_aplicado == Decimal("190.00")
    assert insp.umbral_aplicado == UMBRAL_INICIAL


def test_crea_el_batch_la_primera_vez_y_lo_reutiliza_despues(lote):
    registrar(id_externo="I-1")
    registrar(id_externo="I-2")  # mismo batch B-0001

    assert Batch.objects.filter(lote=lote).count() == 1
    assert Inspeccion.objects.filter(batch__codigo_externo="B-0001").count() == 2


def test_guarda_el_token_y_el_estado_de_origen(lote):
    """D-08: la inspección queda asociada al token que la envió."""
    token, _secreto = crear_token("Simulador planta")

    insp = registrar(token=token, estado_origen="ok").inspeccion

    assert insp.token_ingesta == token
    assert insp.estado_origen == "OK"


def test_normaliza_los_codigos_recibidos(lote):
    """El código de lote se guarda en mayúsculas: «l-001 » encuentra el lote L-001."""
    insp = registrar(codigo_lote=" l-001 ", codigo_batch=" B-0001 ", id_externo=" I-1 ").inspeccion

    assert insp.lote == lote
    assert insp.batch.codigo_externo == "B-0001"
    assert insp.id_externo == "I-1"


# ---------- CP-11 / RN-04: sin receta habilitada ----------

def test_con_la_receta_deshabilitada_el_estado_es_sin_receta(lote, receta):
    deshabilitar(receta)

    insp = registrar(angulo="100.00").inspeccion  # estaría rechazado si hubiera receta

    assert insp.estado.nombre == EstadoInspeccion.SIN_RECETA
    assert insp.receta is None
    assert insp.limite_min_aplicado is None and insp.limite_max_aplicado is None
    assert insp.umbral_aplicado == UMBRAL_INICIAL  # el umbral se copia igual


# ---------- Errores de negocio ----------

def test_un_lote_inexistente_se_rechaza(lote):
    with pytest.raises(LoteInexistente):
        registrar(codigo_lote="L-999")

    assert not Inspeccion.objects.exists()


def test_un_duplicado_se_rechaza_e_informa_la_inspeccion_existente(lote):
    """RN-05: un reintento de la cámara no crea una segunda inspección."""
    primera = registrar().inspeccion

    with pytest.raises(InspeccionDuplicada) as error:
        registrar(angulo="185.00")  # mismo batch e id_externo, aunque cambie el ángulo

    assert error.value.existente == primera
    assert Inspeccion.objects.count() == 1


def test_el_mismo_id_en_otro_batch_no_es_duplicado(lote):
    registrar(codigo_batch="B-0001")
    registrar(codigo_batch="B-0002")

    assert Inspeccion.objects.count() == 2


def test_un_lote_cerrado_no_admite_inspecciones(lote):
    """RN-06: se rechaza y no se crea ni el batch ni la inspección."""
    lote.estado = EstadoLote.objects.get(nombre=EstadoLote.CERRADO)
    lote.save()

    with pytest.raises(LoteCerrado):
        registrar()

    assert not Batch.objects.exists()
    assert not Inspeccion.objects.exists()


def test_un_reintento_despues_de_cerrar_el_lote_es_duplicado(lote):
    """Si la inspección ya estaba guardada, el reintento es duplicado aunque el lote se cerrara después."""
    registrar()
    lote.estado = EstadoLote.objects.get(nombre=EstadoLote.CERRADO)
    lote.save()

    with pytest.raises(InspeccionDuplicada):
        registrar()


# ---------- RN-02: el umbral se copia desde parametro_sistema ----------

def test_copia_el_umbral_vigente_de_parametro_sistema(lote):
    """Si el supervisor cambió el umbral (CU-12), la inspección nueva copia el valor nuevo."""
    ParametroSistema.objects.filter(clave=CLAVE_UMBRAL).update(valor="3.50")

    insp = registrar().inspeccion

    assert insp.umbral_aplicado == Decimal("3.50")


# ---------- Alertas reales (AlertaService de Miguel, K-6) ----------

def test_una_inspeccion_rechazada_genera_una_alerta_critica(lote):
    """CP-10: rechazo = alerta crítica, creada en la misma ingesta."""
    resultado = registrar(angulo="195.00")

    assert len(resultado.alertas) == 1
    assert resultado.alertas[0].severidad.nombre == SeveridadAlerta.CRITICA
    assert Alerta.objects.get().inspeccion == resultado.inspeccion


def test_una_inspeccion_cercana_al_limite_genera_una_advertencia(lote):
    """CP-12: 171° está aprobado, pero a 1° del mínimo (umbral 2°): alerta de advertencia."""
    resultado = registrar(angulo="171.00")

    assert resultado.inspeccion.estado.nombre == EstadoInspeccion.APROBADO
    assert [a.severidad.nombre for a in resultado.alertas] == [SeveridadAlerta.ADVERTENCIA]


@pytest.mark.parametrize("angulo", ["180.00", "172.01"])
def test_una_inspeccion_lejos_del_limite_no_genera_alertas(lote, angulo):
    resultado = registrar(angulo=angulo)

    assert resultado.alertas == []
    assert not Alerta.objects.exists()


def test_sin_receta_no_genera_alertas(lote, receta):
    deshabilitar(receta)

    resultado = registrar(angulo="100.00")

    assert resultado.alertas == []


def test_un_duplicado_no_genera_una_segunda_alerta(lote):
    registrar(angulo="195.00")

    with pytest.raises(InspeccionDuplicada):
        registrar(angulo="195.00")

    assert Alerta.objects.count() == 1


# ---------- Atomicidad: todo o nada ----------

def test_si_fallan_las_alertas_no_queda_nada_guardado(lote):
    """La inspección, el batch y las alertas van en una sola transacción (plan, K-6)."""
    falla = mock.patch.object(servicios_ingesta, "evaluar_alertas", side_effect=RuntimeError("falla de alertas"))
    with falla, pytest.raises(RuntimeError):
        registrar()

    assert not Inspeccion.objects.exists()
    assert not Batch.objects.exists()


def test_las_alertas_reciben_la_inspeccion_guardada(lote):
    with mock.patch.object(servicios_ingesta, "evaluar_alertas", return_value=["alerta"]) as evaluar:
        resultado = registrar(angulo="169.00")

    evaluar.assert_called_once_with(resultado.inspeccion)
    assert resultado.alertas == ["alerta"]


def test_una_carrera_entre_dos_envios_iguales_se_informa_como_duplicado(lote):
    """Si otro envío idéntico se guarda justo entre la revisión y el INSERT, el UNIQUE lo detecta."""
    primera = registrar().inspeccion
    revision_real = Inspeccion.objects.filter

    llamadas = {"n": 0}

    def revision_que_no_ve_al_otro(*args, **kwargs):
        llamadas["n"] += 1
        consulta = revision_real(*args, **kwargs)
        return consulta.none() if llamadas["n"] == 1 else consulta  # la 1ª revisión "no lo ve"

    carrera = mock.patch.object(Inspeccion.objects, "filter", side_effect=revision_que_no_ve_al_otro)
    with carrera, pytest.raises(InspeccionDuplicada) as error:
        registrar()

    assert error.value.existente == primera
    assert Inspeccion.objects.count() == 1
