"""Pruebas de la línea de tiempo del lote (módulo 11): CU-08 · RF-15 y RF-18 · CP-16."""

import pytest
from django.utils import timezone

from alertas.models import Alerta
from alertas.servicios import AlertaService
from inspecciones.consultas import TrazabilidadService
from produccion.models import TipoEventoLote
from tests.datos_reportes import crear_evento, crear_inspeccion, crear_lote, crear_receta, crear_usuario
from usuarios.models import Rol

pytestmark = pytest.mark.django_db


@pytest.fixture
def lote_completo():
    """Lote con apertura, inspecciones (aprobada, rechazada, aprobada cercana al límite) y cierre."""
    lote, batch = crear_lote("L-001", crear_receta("R-06", 170, 190), "2026-11-10 08:00")
    supervisor = crear_usuario(Rol.SUPERVISOR)
    crear_evento(lote, TipoEventoLote.APERTURA, "2026-11-10 08:00", "Apertura del lote", supervisor)
    ok = crear_inspeccion(batch, 180, "2026-11-10 08:05")
    malo = crear_inspeccion(batch, 150, "2026-11-10 08:06")       # rechazada -> alerta crítica
    cerca = crear_inspeccion(batch, 171, "2026-11-10 08:07")      # aprobada a 1° del límite -> advertencia
    crear_evento(lote, TipoEventoLote.CIERRE, "2026-11-10 09:00", "Cierre del lote", supervisor)
    return lote, {"ok": ok, "malo": malo, "cerca": cerca}


def tipos(entradas):
    return [e.tipo for e in entradas]


def test_la_linea_de_tiempo_va_en_orden_cronologico_y_la_alerta_sigue_a_su_inspeccion(lote_completo):
    lote, _ = lote_completo
    entradas = TrazabilidadService.linea_de_tiempo(lote)
    assert tipos(entradas) == [
        "evento",                    # 08:00 apertura
        "inspeccion",                # 08:05 aprobada
        "inspeccion", "alerta",      # 08:06 rechazada + su alerta crítica
        "inspeccion", "alerta",      # 08:07 cercana + su advertencia
        "evento",                    # 09:00 cierre
    ]
    momentos = [e.momento for e in entradas]
    assert momentos == sorted(momentos)


def test_la_alerta_se_ubica_por_la_captura_de_su_inspeccion_y_no_por_su_emision(lote_completo):
    # Las alertas son inmutables y su emisión es «ahora» (auto_now_add), muy posterior a 2026-11-10.
    lote, inspecciones = lote_completo
    alerta = Alerta.objects.get(inspeccion=inspecciones["malo"])
    assert alerta.emitida_en != inspecciones["malo"].capturada_en
    entrada = next(e for e in TrazabilidadService.linea_de_tiempo(lote) if e.tipo == "alerta" and e.ident == alerta.pk)
    assert entrada.momento == inspecciones["malo"].capturada_en
    assert entrada.inspeccion_id == inspecciones["malo"].pk


def test_el_contenido_de_cada_entrada(lote_completo):
    lote, _ = lote_completo
    entradas = TrazabilidadService.linea_de_tiempo(lote)
    apertura, ok, malo, alerta_critica, _cerca, alerta_adv, cierre = entradas
    assert (apertura.titulo, apertura.clase) == ("Apertura", "primary")
    assert "Apertura del lote" in apertura.detalle and "Supervisor Prueba" in apertura.detalle
    assert ok.titulo.startswith("Inspección CAP-") and ok.clase == "success"
    assert "180,00°" in ok.detalle and "Aprobado" in ok.detalle and "170,00° – 190,00°" in ok.detalle
    assert (malo.clase, alerta_critica.clase) == ("danger", "danger")
    assert alerta_critica.titulo == "Alerta crítica" and "Pendiente de visualizar" in alerta_critica.detalle
    assert (alerta_adv.titulo, alerta_adv.clase) == ("Alerta advertencia", "warning")
    assert cierre.titulo == "Cierre"


def test_una_alerta_visualizada_dice_quien_la_vio(lote_completo):
    lote, inspecciones = lote_completo
    supervisor = crear_usuario(Rol.ADMINISTRADOR)
    AlertaService.visualizar(Alerta.objects.get(inspeccion=inspecciones["malo"]), supervisor)
    alertas = [e for e in TrazabilidadService.linea_de_tiempo(lote, "alertas") if "Vista por" in e.detalle]
    assert len(alertas) == 1
    assert "Administrador Prueba" in alertas[0].detalle


@pytest.mark.parametrize(("mostrar", "esperado"), [
    ("eventos", {"evento"}),
    ("inspecciones", {"inspeccion"}),
    ("alertas", {"alerta"}),
    ("todo", {"evento", "inspeccion", "alerta"}),
])
def test_filtrar_por_tipo(lote_completo, mostrar, esperado):
    lote, _ = lote_completo
    assert set(tipos(TrazabilidadService.linea_de_tiempo(lote, mostrar))) == esperado


def test_un_lote_solo_muestra_sus_propias_entradas(lote_completo):
    lote, _ = lote_completo
    otro, batch_otro = crear_lote("L-002", inicio="2026-11-10 08:00")
    crear_inspeccion(batch_otro, 150, "2026-11-10 08:30")
    crear_evento(otro, TipoEventoLote.APERTURA, "2026-11-10 08:00")
    assert len(TrazabilidadService.linea_de_tiempo(lote)) == 7
    assert len(TrazabilidadService.linea_de_tiempo(otro)) == 3   # apertura + inspección + alerta


def test_un_lote_sin_nada_da_lista_vacia():
    lote, _ = crear_lote("L-VACIO")
    assert TrazabilidadService.linea_de_tiempo(lote) == []


def test_entradas_en_el_mismo_instante_van_evento_inspeccion_alerta():
    lote, batch = crear_lote("L-EMPATE", crear_receta())
    crear_inspeccion(batch, 150, "2026-11-10 08:00")                    # inspección + alerta a las 08:00
    crear_evento(lote, TipoEventoLote.OBSERVACION, "2026-11-10 08:00", "Ajuste de la guía")
    assert tipos(TrazabilidadService.linea_de_tiempo(lote)) == ["evento", "inspeccion", "alerta"]


def test_resumen_del_lote(lote_completo):
    lote, _ = lote_completo
    resumen = TrazabilidadService.resumen(lote)
    assert (resumen["total"], resumen["aprobadas"], resumen["rechazadas"], resumen["sin_receta"]) == (3, 2, 1, 0)
    assert resumen["tasa_texto"] == "66,7 %"
    assert (resumen["criticas"], resumen["advertencias"], resumen["pendientes"]) == (1, 1, 2)
    assert resumen["eventos"] == 2
    assert timezone.localtime(resumen["primera"]).strftime("%H:%M") == "08:05"
    assert timezone.localtime(resumen["ultima"]).strftime("%H:%M") == "08:07"


def test_resumen_de_un_lote_vacio():
    lote, _ = crear_lote("L-VACIO")
    resumen = TrazabilidadService.resumen(lote)
    assert (resumen["total"], resumen["tasa"], resumen["criticas"], resumen["eventos"]) == (0, None, 0, 0)


def test_la_linea_de_tiempo_usa_pocas_consultas(lote_completo, django_assert_max_num_queries):
    lote, _ = lote_completo
    # 3 consultas (eventos, inspecciones, alertas) sin importar cuántas filas haya.
    with django_assert_max_num_queries(3):
        TrazabilidadService.linea_de_tiempo(lote)
