"""Pruebas de AlertaService y del modelo Alerta (CP-10, CP-12, RN-07)."""

import pytest
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError

from alertas.models import Alerta, ParametroSistema, SeveridadAlerta
from alertas.reglas import ADVERTENCIA, CRITICA, UMBRAL_POR_DEFECTO
from alertas.servicios import CLAVE_UMBRAL, AlertaService
from auditoria.models import AccionAuditoria, EventoAuditoria
from tests.datos_monitoreo import crear_inspeccion, crear_lote, crear_usuario

pytestmark = pytest.mark.django_db


@pytest.fixture
def batch():
    return crear_lote()[1]


def test_rechazo_crea_alerta_critica(batch):  # CP-10
    alerta = crear_inspeccion(batch, 195).alerta
    assert alerta.severidad.nombre == CRITICA
    assert not alerta.visualizada


def test_cercania_crea_advertencia(batch):  # CP-12
    assert crear_inspeccion(batch, 189).alerta.severidad.nombre == ADVERTENCIA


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
    assert AlertaService.ultimo_cambio_umbral().modificado_por == supervisor


def test_la_migracion_carga_el_umbral_inicial():
    """alertas/0004: el umbral vigente está en la tabla desde la instalación, sin autor."""
    parametro = ParametroSistema.objects.get(clave=CLAVE_UMBRAL)
    assert parametro.valor == str(UMBRAL_POR_DEFECTO)
    assert parametro.modificado_por is None


def test_si_falta_la_fila_se_usa_el_umbral_por_defecto():
    ParametroSistema.objects.filter(clave=CLAVE_UMBRAL).delete()
    assert AlertaService.obtener_umbral() == UMBRAL_POR_DEFECTO
    assert AlertaService.ultimo_cambio_umbral() is None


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
    assert inspeccion.alerta.severidad.nombre == ADVERTENCIA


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


def test_el_catalogo_de_severidades_coincide_con_las_constantes():
    nombres = set(SeveridadAlerta.objects.values_list("nombre", flat=True))
    assert nombres == {SeveridadAlerta.CRITICA, SeveridadAlerta.ADVERTENCIA}


def test_una_alerta_nueva_queda_pendiente(batch):
    alerta = crear_inspeccion(batch, 195).alerta
    assert Alerta.objects.filter(pk=alerta.pk, visualizada_en__isnull=True).exists()
    assert alerta.critica


def test_quien_y_cuando_se_guardan_juntos(batch):
    """CHECK de la base de datos: no puede quedar la fecha de visualización sin la persona."""
    alerta = crear_inspeccion(batch, 195).alerta
    with pytest.raises(IntegrityError), transaction.atomic():
        Alerta.objects.filter(pk=alerta.pk).update(visualizada_en=alerta.emitida_en)


def test_cambiar_el_umbral_queda_en_la_auditoria():
    """RF-20: el cambio de un parámetro del sistema queda en la bitácora."""
    supervisor = crear_usuario("Supervisor")
    AlertaService.actualizar_umbral("3", supervisor)
    evento = EventoAuditoria.objects.get(entidad="parametro_sistema")
    assert evento.usuario == supervisor
    assert evento.accion.nombre == AccionAuditoria.MODIFICACION
    assert evento.valor_previo == {"umbral_alerta_grados": "2.00"}
    assert evento.valor_nuevo == {"umbral_alerta_grados": "3.00"}
