"""Pruebas de AlertaService y del modelo Alerta (CP-10, CP-12, RN-07)."""

import pytest
from django.db.models import ProtectedError

from alertas.models import Alerta
from alertas.reglas import ADVERTENCIA, CRITICA, UMBRAL_POR_DEFECTO
from alertas.servicios import AlertaService
from tests.datos_monitoreo import crear_inspeccion, crear_lote, crear_usuario

pytestmark = pytest.mark.django_db


@pytest.fixture
def batch():
    return crear_lote()[1]


def test_rechazo_crea_alerta_critica(batch):  # CP-10
    alerta = crear_inspeccion(batch, 195).alerta
    assert alerta.severidad == CRITICA
    assert not alerta.visualizada


def test_cercania_crea_advertencia(batch):  # CP-12
    assert crear_inspeccion(batch, 189).alerta.severidad == ADVERTENCIA


def test_aprobado_normal_y_sin_receta_no_crean_alerta(batch):
    crear_inspeccion(batch, 180)
    crear_inspeccion(batch, 183, con_receta=False)
    assert Alerta.objects.count() == 0


def test_evaluar_es_idempotente(batch):
    inspeccion = crear_inspeccion(batch, 195)
    AlertaService.evaluar(inspeccion)
    AlertaService.evaluar(inspeccion)
    assert Alerta.objects.count() == 1


def test_umbral_por_defecto_y_actualizacion():  # CP-12 / HU10
    supervisor = crear_usuario("Supervisor")
    assert AlertaService.obtener_umbral() == UMBRAL_POR_DEFECTO
    AlertaService.actualizar_umbral("3,5", supervisor)
    assert str(AlertaService.obtener_umbral()) == "3.50"
    assert AlertaService.ultimo_cambio_umbral().actualizado_por == supervisor


def test_umbral_invalido_se_rechaza_y_no_cambia():
    supervisor = crear_usuario("Supervisor")
    with pytest.raises(ValueError):
        AlertaService.actualizar_umbral("99", supervisor)
    assert AlertaService.obtener_umbral() == UMBRAL_POR_DEFECTO


def test_cambiar_umbral_no_altera_alertas_historicas(batch):
    """RN-02: la inspección conserva el umbral con que se evaluó."""
    inspeccion = crear_inspeccion(batch, 189)  # con umbral 2: advertencia
    AlertaService.actualizar_umbral("0", crear_usuario("Supervisor"))
    inspeccion.refresh_from_db()
    assert str(inspeccion.umbral_aplicado) == "2.00"
    assert inspeccion.alerta.severidad == ADVERTENCIA


def test_visualizar_registra_quien_y_cuando(batch):
    operador = crear_usuario("Operador")
    alerta = crear_inspeccion(batch, 195).alerta
    AlertaService.visualizar(alerta, operador)
    assert alerta.visualizada and alerta.visualizada_por == operador and alerta.visualizada_en


def test_segunda_visualizacion_conserva_al_primero(batch):
    primero, segundo = crear_usuario("Operador"), crear_usuario("Supervisor")
    alerta = crear_inspeccion(batch, 195).alerta
    AlertaService.visualizar(alerta, primero)
    AlertaService.visualizar(alerta, segundo)
    assert alerta.visualizada_por == primero


def test_una_alerta_no_se_elimina(batch):  # RN-07
    alerta = crear_inspeccion(batch, 195).alerta
    with pytest.raises(ProtectedError):
        alerta.delete()
    assert Alerta.objects.count() == 1
