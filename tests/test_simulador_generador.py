"""Pruebas del generador del simulador (módulo 7 · contrato K-7).

Son pruebas puras: no usan la base de datos ni la red. Las reglas de la API y de
alertas se comparan con las funciones reales del sistema (calcular_estado y
severidad_alerta), para asegurar que «cercano» y «rechazado» significan lo mismo
para el simulador y para el servidor.
"""

import json
from collections import Counter
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from alertas.models import SeveridadAlerta
from alertas.reglas import severidad_alerta
from inspecciones.api.serializadores import InspeccionEntradaSerializer
from inspecciones.models import EstadoInspeccion
from inspecciones.servicios_ingesta import calcular_estado
from simulador.generador import (
    APROBADO,
    CERCANO,
    ORIGEN_NOK,
    ORIGEN_OK,
    RECHAZADO,
    ConfiguracionGenerador,
    Generador,
)

INICIO = datetime(2026, 11, 14, 8, 0, tzinfo=ZoneInfo("America/Santiago"))
MIN, MAX = Decimal("170.00"), Decimal("190.00")
UMBRAL = Decimal("2.00")  # umbral de alerta inicial (alertas/0004_umbral_inicial)


def config(**cambios):
    datos = dict(codigo_lote="L-001", limite_min=MIN, limite_max=MAX, inicio=INICIO)
    datos.update(cambios)
    return ConfiguracionGenerador(**datos)


def generador(semilla=7, **cambios):
    return Generador(config(**cambios), semilla=semilla)


# ---------- Formato del contrato K-7 ----------

def test_cada_resultado_tiene_los_campos_del_contrato():
    resultado = generador().siguiente()

    assert set(resultado) == {"idExterno", "codigoLote", "codigoBatch", "anguloGrados",
                              "timestampCaptura", "estadoOrigen"}
    assert resultado["codigoLote"] == "L-001"
    json.dumps(resultado)  # se puede enviar como JSON sin conversiones


def test_los_resultados_pasan_la_validacion_de_la_api():
    """Lo que genera el simulador lo acepta el serializador real de la API (RF-07)."""
    for resultado in generador().generar(200):
        entrada = InspeccionEntradaSerializer(data=resultado)
        assert entrada.is_valid(), entrada.errors


def test_los_batches_e_identificadores_son_correlativos_y_unicos():
    resultados = generador().generar(3)

    assert [r["codigoBatch"] for r in resultados] == ["B-000001", "B-000002", "B-000003"]
    assert [r["idExterno"] for r in resultados] == ["B-000001-1", "B-000002-1", "B-000003-1"]


def test_se_puede_continuar_desde_otro_numero_de_batch():
    """Para reanudar una simulación sin chocar con batches ya enviados (RN-05)."""
    assert generador(primer_batch=501).siguiente()["codigoBatch"] == "B-000501"


def test_un_batch_por_intervalo_con_zona_horaria():
    resultados = generador(intervalo=timedelta(seconds=30)).generar(3)
    momentos = [datetime.fromisoformat(r["timestampCaptura"]) for r in resultados]

    assert momentos[0] == INICIO
    assert momentos[2] - momentos[0] == timedelta(seconds=60)
    assert all(m.tzinfo is not None for m in momentos)


def test_el_tiempo_avanza_aunque_se_empiece_en_otro_batch():
    primero = generador(primer_batch=10).siguiente()

    assert datetime.fromisoformat(primero["timestampCaptura"]) == INICIO


# ---------- Ángulos: cada tipo cumple su definición ----------

@pytest.mark.parametrize("semilla", range(20))
def test_un_aprobado_queda_lejos_de_los_limites_y_no_genera_alerta(semilla):
    g = generador(semilla)
    angulo = g.angulo(APROBADO)

    assert calcular_estado(angulo, MIN, MAX) == EstadoInspeccion.APROBADO
    assert severidad_alerta(EstadoInspeccion.APROBADO, angulo, MIN, MAX, UMBRAL) is None


@pytest.mark.parametrize("semilla", range(20))
def test_un_cercano_esta_aprobado_pero_genera_advertencia(semilla):
    angulo = generador(semilla).angulo(CERCANO)

    assert calcular_estado(angulo, MIN, MAX) == EstadoInspeccion.APROBADO
    assert severidad_alerta(EstadoInspeccion.APROBADO, angulo, MIN, MAX, UMBRAL) == SeveridadAlerta.ADVERTENCIA


@pytest.mark.parametrize("semilla", range(20))
def test_un_rechazado_queda_fuera_del_rango(semilla):
    angulo = generador(semilla).angulo(RECHAZADO)

    assert calcular_estado(angulo, MIN, MAX) == EstadoInspeccion.RECHAZADO
    assert Decimal(0) <= angulo < Decimal(360)


def test_los_angulos_tienen_dos_decimales():
    for resultado in generador().generar(100):
        assert Decimal(str(resultado["anguloGrados"])).as_tuple().exponent >= -2


def test_un_rechazo_nunca_sale_de_0_a_360():
    """Con una receta pegada a 0°, los rechazos solo pueden caer por encima."""
    g = generador(limite_min=Decimal("0.00"), limite_max=Decimal("20.00"))

    for _ in range(50):
        assert g.angulo(RECHAZADO) > Decimal("20.00")


# ---------- Proporciones y estado de origen ----------

def test_la_mezcla_respeta_las_proporciones_aproximadas():
    g = generador(semilla=1, proporcion_rechazo=0.10, proporcion_cercano=0.20)
    tipos = Counter(g.elegir_tipo() for _ in range(5000))

    assert tipos[RECHAZADO] / 5000 == pytest.approx(0.10, abs=0.02)
    assert tipos[CERCANO] / 5000 == pytest.approx(0.20, abs=0.02)


def test_sin_proporciones_todo_sale_aprobado():
    g = generador(proporcion_rechazo=0, proporcion_cercano=0)

    assert {g.elegir_tipo() for _ in range(200)} == {APROBADO}


def test_el_estado_de_origen_coincide_con_el_calculo_del_sistema():
    for resultado in generador(proporcion_rechazo=0.5).generar(200):
        estado = calcular_estado(Decimal(str(resultado["anguloGrados"])), MIN, MAX)
        esperado = ORIGEN_NOK if estado == EstadoInspeccion.RECHAZADO else ORIGEN_OK
        assert resultado["estadoOrigen"] == esperado


# ---------- Reproducibilidad ----------

def test_la_misma_semilla_produce_la_misma_secuencia():
    assert generador(semilla=42).generar(20) == generador(semilla=42).generar(20)


def test_semillas_distintas_producen_secuencias_distintas():
    assert generador(semilla=1).generar(20) != generador(semilla=2).generar(20)


# ---------- Configuración inválida ----------

@pytest.mark.parametrize("cambios", [
    {"limite_min": Decimal(190), "limite_max": Decimal(170)},       # mínimo mayor que máximo
    {"limite_max": Decimal(360)},                                    # 360 no es un ángulo válido
    {"inicio": datetime(2026, 11, 14, 8, 0)},                        # sin zona horaria
    {"proporcion_rechazo": 0.7, "proporcion_cercano": 0.5},          # suman más de 1
    {"proporcion_rechazo": -0.1},
    {"intervalo": timedelta(0)},
    {"limite_min": Decimal(170), "limite_max": Decimal(173)},       # rango demasiado angosto para el margen
])
def test_una_configuracion_invalida_se_rechaza(cambios):
    with pytest.raises(ValueError):
        config(**cambios)


def test_el_inicio_en_utc_tambien_sirve():
    resultado = generador(inicio=datetime(2026, 11, 14, 11, 0, tzinfo=UTC)).siguiente()

    assert resultado["timestampCaptura"].endswith("+00:00")


# ---------- Prefijo del código de batch ----------

def test_el_prefijo_de_batch_se_puede_cambiar():
    resultado = generador(prefijo_batch="DEMO-B-").siguiente()

    assert resultado["codigoBatch"] == "DEMO-B-000001"
    assert resultado["idExterno"] == "DEMO-B-000001-1"


@pytest.mark.parametrize("prefijo", ["", "   ", "X" * 31])
def test_un_prefijo_de_batch_invalido_se_rechaza(prefijo):
    with pytest.raises(ValueError):
        config(prefijo_batch=prefijo)
