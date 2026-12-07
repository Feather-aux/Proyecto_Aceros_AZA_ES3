"""Evolución en el tiempo del ángulo medio y de la tasa (HU06 · observación 12 del docente, ES3).

HU06: «dado que selecciono un rango de fechas […] el sistema dibuja la gráfica de tasa de
aprobación/rechazo y la evolución del ángulo medio; cuando comparo dos recetas, despliega ambas
curvas superpuestas». Se prueban la regla del tamaño del tramo, el cálculo y las dos pantallas.
"""

import re
from datetime import date, timedelta

import pytest
from django.contrib.staticfiles import finders
from django.urls import reverse

from inspecciones.consultas import IndicadorService, elegir_granularidad, etiqueta_de_tramo
from tests.datos_reportes import CLAVE, crear_inspeccion, crear_lote, crear_receta, crear_usuario, momento
from usuarios.models import Rol

pytestmark = pytest.mark.django_db


@pytest.fixture
def datos():
    """R-06 (170–190°): el 10-11 dos aprobadas y una rechazada; el 12-11 una aprobada. R-08: el 11-11 una aprobada."""
    r06, r08 = crear_receta("R-06", 170, 190), crear_receta("R-08", 160, 185)
    _, b06 = crear_lote("L-001", r06, "2026-11-10 08:00")
    _, b08 = crear_lote("L-002", r08, "2026-11-11 15:00")
    crear_inspeccion(b06, 180, "2026-11-10 08:05")
    crear_inspeccion(b06, 182, "2026-11-10 09:10")
    crear_inspeccion(b06, 150, "2026-11-10 09:20")
    crear_inspeccion(b08, 170, "2026-11-11 15:00")
    crear_inspeccion(b06, 186, "2026-11-12 10:00")
    return {"r06": r06, "r08": r08}


@pytest.fixture
def supervisor(client):
    usuario = crear_usuario(Rol.SUPERVISOR)
    client.login(username=usuario.email, password=CLAVE)
    return usuario


# ---------- Reglas del tramo ----------

@pytest.mark.parametrize("dias, esperado", [(1, "hour"), (2, "hour"), (3, "day"), (92, "day"), (93, "week")])
def test_el_tramo_depende_del_largo_del_periodo(dias, esperado):
    inicio = momento("2026-11-01 00:00")
    assert elegir_granularidad(inicio, inicio + timedelta(days=dias)) == esperado


def test_etiquetas_del_eje():
    instante = momento("2026-12-07 14:00")
    assert etiqueta_de_tramo(instante, "hour") == "07-12 14:00"
    assert etiqueta_de_tramo(instante, "day") == "07-12"
    assert etiqueta_de_tramo(instante, "week") == "sem. 07-12"


# ---------- Cálculo ----------

def test_sin_inspecciones_no_hay_grafico():
    assert IndicadorService.evolucion(date(2026, 1, 1), date(2026, 1, 5)) is None


def test_la_planta_por_dia_con_un_punto_por_dia_del_periodo(datos):
    evolucion = IndicadorService.evolucion(date(2026, 11, 10), date(2026, 11, 13))

    assert evolucion["granularidad"] == "día"
    assert evolucion["etiquetas"] == ["10-11", "11-11", "12-11", "13-11"]
    planta, = evolucion["series"]
    assert planta["nombre"] == "Planta"
    assert planta["inspecciones"] == [3, 1, 1, 0]
    assert planta["tasas"] == [66.7, 100.0, 100.0, None]      # 13-11 sin datos: la línea se corta
    assert planta["angulos"][0] == pytest.approx(170.67)       # (180 + 182 + 150) / 3


def test_un_periodo_corto_va_por_hora(datos):
    evolucion = IndicadorService.evolucion(date(2026, 11, 10), date(2026, 11, 10))

    assert evolucion["granularidad"] == "hora"
    assert len(evolucion["etiquetas"]) == 24
    assert evolucion["series"][0]["inspecciones"][8:10] == [1, 2]   # 08:00 y 09:00


def test_las_recetas_se_superponen_en_el_orden_pedido(datos):
    evolucion = IndicadorService.evolucion(date(2026, 11, 10), date(2026, 11, 12),
                                           recetas=[datos["r08"], datos["r06"]])

    r08, r06 = evolucion["series"]
    assert (r08["nombre"], r06["nombre"]) == ("R-08", "R-06")
    assert r08["inspecciones"] == [0, 1, 0]
    assert r06["inspecciones"] == [3, 0, 1]
    assert r06["tasas"] == [66.7, None, 100.0]


def test_sin_fechas_el_eje_va_de_la_primera_a_la_ultima_inspeccion(datos):
    evolucion = IndicadorService.evolucion()
    assert evolucion["etiquetas"][0] == "10-11" and evolucion["etiquetas"][-1] == "12-11"


def test_un_periodo_largo_va_por_semana(datos):
    evolucion = IndicadorService.evolucion(date(2026, 8, 1), date(2026, 11, 30))
    assert evolucion["granularidad"] == "semana"
    assert evolucion["etiquetas"][0].startswith("sem. ")
    assert sum(evolucion["series"][0]["inspecciones"]) == 5


# ---------- Pantallas ----------

def test_indicadores_muestra_la_evolucion_de_la_planta(client, datos, supervisor):
    respuesta = client.get(reverse("reportes:indicadores"), {"desde": "2026-11-10", "hasta": "2026-11-12"})
    contenido = respuesta.content.decode()

    assert respuesta.context["evolucion"]["grafico"]["series"][0]["nombre"] == "Planta"
    assert 'id="grafico-evolucion-angulo"' in contenido and 'id="grafico-evolucion-tasa"' in contenido
    assert 'id="datos-evolucion"' in contenido and "js/evolucion.js" in contenido
    assert "Ver los datos del gráfico en una tabla" in contenido   # la tabla equivalente


def test_comparar_superpone_las_curvas_de_las_recetas(client, datos, supervisor):
    respuesta = client.get(reverse("reportes:comparar"), {"recetas": [datos["r06"].pk, datos["r08"].pk],
                                                          "desde": "2026-11-10", "hasta": "2026-11-12"})
    nombres = [s["nombre"] for s in respuesta.context["evolucion"]["grafico"]["series"]]
    assert nombres == ["R-06", "R-08"]
    assert "curvas superpuestas" in respuesta.content.decode()


def test_un_periodo_sin_datos_no_dibuja_la_evolucion(client, datos, supervisor):
    respuesta = client.get(reverse("reportes:indicadores"), {"desde": "2025-01-01", "hasta": "2025-01-31"})
    assert respuesta.context["evolucion"] is None
    assert "grafico-evolucion-angulo" not in respuesta.content.decode()


def test_el_script_esta_en_el_proyecto_y_no_se_carga_de_internet(client, datos, supervisor):
    assert finders.find("js/evolucion.js") is not None
    contenido = client.get(reverse("reportes:indicadores")).content.decode()
    assert not re.search(r'<script[^>]+src="https?://', contenido)
