"""Pruebas de las pantallas de los módulos 11 y 12: permisos, descargas, línea de tiempo y gráficos.

CU-06 a CU-09 · RF-15 a RF-18 · CP-15, CP-16 y CP-22 · RBAC (RF-04).
"""

import csv
import io
import logging
import re

import pytest
from django.contrib.staticfiles import finders
from django.urls import reverse
from django.utils import timezone

from inspecciones.models import EstadoInspeccion
from produccion.models import TipoEventoLote
from recetas.models import Receta
from tests.datos_reportes import CLAVE, crear_evento, crear_inspeccion, crear_lote, crear_receta, crear_usuario
from usuarios.models import Rol

pytestmark = pytest.mark.django_db


@pytest.fixture
def datos():
    """L-001 (R-06): 2 aprobadas y 1 rechazada. L-002 (R-08): 1 aprobada."""
    r06, r08 = crear_receta("R-06", 170, 190), crear_receta("R-08", 160, 185)
    lote1, batch1 = crear_lote("L-001", r06, "2026-11-10 08:00")
    lote2, batch2 = crear_lote("L-002", r08, "2026-11-11 15:00")
    crear_evento(lote1, TipoEventoLote.APERTURA, "2026-11-10 08:00", "Apertura del lote")
    crear_inspeccion(batch1, 180, "2026-11-10 08:05", id_externo="CAP-1")
    crear_inspeccion(batch1, 181, "2026-11-10 08:06", id_externo="CAP-2")
    crear_inspeccion(batch1, 150, "2026-11-10 08:07", id_externo="CAP-3")
    crear_inspeccion(batch2, 170, "2026-11-11 15:00", id_externo="CAP-4")
    return {"lote1": lote1, "lote2": lote2, "r06": r06, "r08": r08}


def entrar(client, rol):
    usuario = crear_usuario(rol)
    client.login(username=usuario.email, password=CLAVE)
    return usuario


@pytest.fixture
def supervisor(client):
    return entrar(client, Rol.SUPERVISOR)


def filas_csv(respuesta):
    texto = respuesta.content.decode("utf-8").lstrip("﻿")
    lectura = list(csv.reader(io.StringIO(texto), delimiter=";"))
    return [dict(zip(lectura[0], f, strict=True)) for f in lectura[1:]]


# ---------- Permisos (RBAC) ----------

def urls(datos):
    return {
        "trazabilidad": reverse("reportes:trazabilidad"),
        "trazabilidad_lote": reverse("reportes:trazabilidad_lote", args=[datos["lote1"].pk]),
        "exportar_csv": reverse("reportes:exportar_csv"),
        "exportar_pdf": reverse("reportes:exportar_pdf"),
        "indicadores": reverse("reportes:indicadores"),
        "comparar": reverse("reportes:comparar"),
    }


NOMBRES = ["trazabilidad", "trazabilidad_lote", "exportar_csv", "exportar_pdf", "indicadores", "comparar"]


@pytest.mark.parametrize("nombre", NOMBRES)
def test_sin_sesion_redirige_al_login(client, datos, nombre):
    respuesta = client.get(urls(datos)[nombre])
    assert respuesta.status_code == 302
    assert respuesta["Location"].startswith("/accounts/login/")


@pytest.mark.parametrize("nombre", NOMBRES)
def test_el_operador_recibe_403(client, datos, nombre):
    entrar(client, Rol.OPERADOR)
    assert client.get(urls(datos)[nombre]).status_code == 403


@pytest.mark.parametrize("rol", [Rol.SUPERVISOR, Rol.ADMINISTRADOR])
@pytest.mark.parametrize("nombre", NOMBRES)
def test_supervisor_y_administrador_entran(client, datos, nombre, rol):
    entrar(client, rol)
    assert client.get(urls(datos)[nombre]).status_code == 200


@pytest.mark.parametrize("nombre", ["exportar_csv", "exportar_pdf"])
def test_las_exportaciones_solo_aceptan_get(client, datos, supervisor, nombre):
    assert client.post(urls(datos)[nombre]).status_code == 405


# ---------- Exportación CSV ----------

def test_descarga_csv_con_nombre_y_tipo_correctos(client, datos, supervisor):
    respuesta = client.get(reverse("reportes:exportar_csv"))
    assert respuesta["Content-Type"] == "text/csv; charset=utf-8"
    assert re.fullmatch(r'attachment; filename="historial_inspecciones_\d{8}_\d{4}\.csv"',
                        respuesta["Content-Disposition"])
    assert "no-cache" in respuesta["Cache-Control"] or "no-store" in respuesta["Cache-Control"]
    assert respuesta.content.startswith("﻿".encode())
    assert len(filas_csv(respuesta)) == 4


def test_el_csv_respeta_los_mismos_filtros_del_historial(client, datos, supervisor):
    rechazado = EstadoInspeccion.objects.get(nombre=EstadoInspeccion.RECHAZADO)
    por_estado = filas_csv(client.get(reverse("reportes:exportar_csv"), {"estado": rechazado.pk}))
    assert [f["Identificador"] for f in por_estado] == ["CAP-3"]

    por_lote = filas_csv(client.get(reverse("reportes:exportar_csv"), {"lote": datos["lote2"].pk}))
    assert [f["Identificador"] for f in por_lote] == ["CAP-4"]

    por_receta = filas_csv(client.get(reverse("reportes:exportar_csv"), {"receta": datos["r06"].pk}))
    assert len(por_receta) == 3

    por_dia = filas_csv(client.get(reverse("reportes:exportar_csv"), {"desde": "2026-11-11", "hasta": "2026-11-11"}))
    assert [f["Identificador"] for f in por_dia] == ["CAP-4"]


def test_el_csv_va_de_la_mas_reciente_a_la_mas_antigua_como_el_historial(client, datos, supervisor):
    ids = [f["Identificador"] for f in filas_csv(client.get(reverse("reportes:exportar_csv")))]
    assert ids == ["CAP-4", "CAP-3", "CAP-2", "CAP-1"]


def test_solo_turno_exporta_unicamente_el_turno_actual(client, datos, supervisor):
    _, batch = crear_lote("L-HOY", datos["r06"], "2026-11-10 08:00")
    crear_inspeccion(batch, 180, timezone.now(), id_externo="CAP-HOY")
    respuesta = client.get(reverse("reportes:exportar_csv"), {"solo_turno": "on"})
    assert [f["Identificador"] for f in filas_csv(respuesta)] == ["CAP-HOY"]


def test_solo_turno_nombra_el_mismo_turno_que_filtro_aunque_cambie_el_turno(client, datos, supervisor, monkeypatch,
                                                                             caplog):
    """Si la exportación cae justo en un cambio de turno, el texto del filtro no puede nombrar otro turno."""
    from datetime import timedelta

    from inspecciones import views

    ahora = timezone.localtime()
    turnos = iter([
        ("Tarde", ahora - timedelta(hours=1), ahora + timedelta(minutes=1)),
        ("Noche", ahora + timedelta(minutes=1), ahora + timedelta(hours=8)),  # lo que daría una 2.ª llamada
    ])
    monkeypatch.setattr(views, "turno_actual", lambda: next(turnos))
    with caplog.at_level(logging.INFO, logger="inspecciones.exportaciones"):
        client.get(reverse("reportes:exportar_csv"), {"solo_turno": "on"})
    mensaje = next(r.getMessage() for r in caplog.records if r.name == "inspecciones.exportaciones")
    assert "Solo el turno actual (Tarde)" in mensaje

def test_filtros_invalidos_vuelven_al_historial_con_un_aviso(client, datos, supervisor):
    respuesta = client.get(reverse("reportes:exportar_csv"), {"desde": "2026-11-12", "hasta": "2026-11-10"})
    assert respuesta.status_code == 302
    assert respuesta["Location"] == f"{reverse('monitoreo:historial')}?desde=2026-11-12&hasta=2026-11-10"
    assert [str(m) for m in respuesta.wsgi_request._messages] == [
        "No se pudo exportar: revisa los filtros del historial."
    ]


def test_filtro_con_un_id_que_no_existe_tambien_se_rechaza(client, datos, supervisor):
    respuesta = client.get(reverse("reportes:exportar_csv"), {"lote": "99999"})
    assert respuesta.status_code == 302


def test_cada_exportacion_queda_en_el_log_con_quien_la_hizo(client, datos, supervisor, caplog):
    with caplog.at_level(logging.INFO, logger="inspecciones.exportaciones"):
        client.get(reverse("reportes:exportar_csv"), {"desde": "2026-11-10", "hasta": "2026-11-10"})
        client.get(reverse("reportes:exportar_pdf"))
    mensajes = [r.getMessage() for r in caplog.records if r.name == "inspecciones.exportaciones"]
    assert len(mensajes) == 2
    assert "CSV por supervisor@aza.cl (Supervisor): 3 filas" in mensajes[0]
    assert "Desde: 10-11-2026" in mensajes[0]
    assert "PDF por supervisor@aza.cl (Supervisor): 4 filas; filtros: ninguno" in mensajes[1]


def test_una_exportacion_denegada_no_deja_registro(client, datos, caplog):
    entrar(client, Rol.OPERADOR)
    with caplog.at_level(logging.INFO, logger="inspecciones.exportaciones"):
        client.get(reverse("reportes:exportar_csv"))
    assert not [r for r in caplog.records if r.name == "inspecciones.exportaciones"]


# ---------- Exportación PDF ----------

def test_descarga_pdf_con_nombre_y_tipo_correctos(client, datos, supervisor):
    respuesta = client.get(reverse("reportes:exportar_pdf"), {"estado": EstadoInspeccion.objects.first().pk})
    assert respuesta["Content-Type"] == "application/pdf"
    assert re.fullmatch(r'attachment; filename="historial_inspecciones_\d{8}_\d{4}\.pdf"',
                        respuesta["Content-Disposition"])
    assert respuesta.content.startswith(b"%PDF-")


def test_pdf_con_filtros_invalidos_redirige_al_historial(client, datos, supervisor):
    respuesta = client.get(reverse("reportes:exportar_pdf"), {"lote": "abc"})
    assert respuesta.status_code == 302
    assert respuesta["Location"].startswith(reverse("monitoreo:historial"))


# ---------- Trazabilidad ----------

def test_sin_lote_elegido_solo_se_ve_el_selector(client, datos, supervisor):
    respuesta = client.get(reverse("reportes:trazabilidad"))
    contenido = respuesta.content.decode()
    assert "Elige un lote" in contenido
    assert "L-001" in contenido and "L-002" in contenido     # ambos lotes en el selector
    assert "Línea de tiempo" not in contenido


def test_la_pagina_de_un_lote_muestra_cabecera_y_linea_de_tiempo(client, datos, supervisor):
    respuesta = client.get(reverse("reportes:trazabilidad_lote", args=[datos["lote1"].pk]))
    contenido = respuesta.content.decode()
    assert "Lote L-001" in contenido
    assert "Línea de tiempo" in contenido
    assert "Apertura del lote" in contenido
    assert "Inspección CAP-3" in contenido
    assert "Alerta crítica" in contenido
    assert respuesta.context["total"] == 5                  # apertura + 3 inspecciones + 1 alerta
    assert "66,7 %" in contenido                            # resumen: 2 de 3
    assert reverse("monitoreo:detalle", args=[datos["lote1"].batches.first().inspecciones.first().pk]) in contenido


def test_el_lote_tambien_se_elige_con_el_parametro_lote(client, datos, supervisor):
    respuesta = client.get(reverse("reportes:trazabilidad"), {"lote": datos["lote2"].pk})
    assert "Lote L-002" in respuesta.content.decode()


def test_un_lote_inexistente_da_404_por_ruta_y_selector_vacio_por_parametro(client, datos, supervisor):
    assert client.get(reverse("reportes:trazabilidad_lote", args=[99999])).status_code == 404
    respuesta = client.get(reverse("reportes:trazabilidad"), {"lote": "99999"})
    assert respuesta.status_code == 200
    assert "Línea de tiempo" not in respuesta.content.decode()


def test_filtrar_la_linea_de_tiempo_por_tipo(client, datos, supervisor):
    url = reverse("reportes:trazabilidad_lote", args=[datos["lote1"].pk])
    solo_alertas = client.get(url, {"mostrar": "alertas"})
    assert solo_alertas.context["total"] == 1
    assert "Inspección CAP-1" not in solo_alertas.content.decode()
    # Un valor raro no rompe la página: se muestra todo.
    assert client.get(url, {"mostrar": "cualquier-cosa"}).context["total"] == 5


def test_la_linea_de_tiempo_se_pagina_de_a_50(client, supervisor):
    lote, batch = crear_lote("L-GRANDE", crear_receta("R-06"), "2026-11-10 08:00")
    for n in range(60):
        crear_inspeccion(batch, 180, f"2026-11-10 09:{n:02d}", id_externo=f"X-{n:02d}")
    url = reverse("reportes:trazabilidad_lote", args=[lote.pk])
    primera = client.get(url)
    assert (primera.context["total"], len(primera.context["entradas"])) == (60, 50)
    segunda = client.get(url, {"pagina": 2})
    assert len(segunda.context["entradas"]) == 10
    assert "pagina=2" in primera.content.decode()


# ---------- Indicadores ----------

def test_el_dashboard_muestra_tasas_por_receta_turno_y_lote(client, datos, supervisor):
    contexto = client.get(reverse("reportes:indicadores")).context
    assert contexto["total"]["total"] == 4
    assert contexto["total"]["tasa_texto"] == "75,0 %"
    assert [f["nombre"] for f in contexto["por_receta"]] == ["R-06", "R-08"]
    assert [f["nombre"] for f in contexto["por_lote"]] == ["L-002", "L-001"]
    assert {f["nombre"]: f["total"] for f in contexto["por_turno"]} == {"Mañana": 3, "Tarde": 1, "Noche": 0}


def test_el_dashboard_dibuja_la_pagina_con_las_tres_secciones(client, datos, supervisor):
    contenido = client.get(reverse("reportes:indicadores")).content.decode()
    for texto in ("Por receta", "Por turno", "Por lote", "75,0 %", "Sin inspecciones evaluadas"):
        # «Sin inspecciones evaluadas» sale por el turno de noche, que no tuvo inspecciones.
        assert texto in contenido


def test_el_dashboard_acepta_un_periodo(client, datos, supervisor):
    contexto = client.get(reverse("reportes:indicadores"), {"desde": "2026-11-11", "hasta": "2026-11-11"}).context
    assert contexto["total"]["total"] == 1
    assert [f["nombre"] for f in contexto["por_receta"]] == ["R-08"]


def test_periodo_invertido_muestra_el_error_y_ninguna_cifra(client, datos, supervisor):
    respuesta = client.get(reverse("reportes:indicadores"), {"desde": "2026-11-12", "hasta": "2026-11-10"})
    assert respuesta.status_code == 200
    contenido = respuesta.content.decode()
    assert "La fecha inicial no puede ser posterior a la final." in contenido
    assert "Por receta" not in contenido
    assert "total" not in respuesta.context


def test_dashboard_sin_datos_no_se_cae(client, supervisor):
    respuesta = client.get(reverse("reportes:indicadores"))
    assert respuesta.status_code == 200
    assert "Sin inspecciones en el período" in respuesta.content.decode()


# ---------- Comparación de recetas ----------

def test_comparar_sin_elegir_muestra_solo_el_formulario(client, datos, supervisor):
    respuesta = client.get(reverse("reportes:comparar"))
    assert respuesta.status_code == 200
    assert "grafico-tasa" not in respuesta.content.decode()


def test_comparar_dos_recetas_arma_los_datos_del_grafico(client, datos, supervisor):
    respuesta = client.get(reverse("reportes:comparar"), {"recetas": [datos["r08"].pk, datos["r06"].pk]})
    assert respuesta.context["grafico"] == {
        "etiquetas": ["R-06", "R-08"],             # el formulario las entrega por código
        "tasas": [66.7, 100.0],
        "aprobadas": [2, 1],
        "rechazadas": [1, 0],
        "sin_receta": [0, 0],
    }
    contenido = respuesta.content.decode()
    assert 'id="datos-comparacion"' in contenido
    assert 'id="grafico-tasa"' in contenido and 'id="grafico-conteos"' in contenido
    assert "js/chart.umd.min.js" in contenido and "js/comparar.js" in contenido
    assert "160,00° – 185,00°" in contenido        # la tabla repite los datos del gráfico


def test_una_receta_sin_inspecciones_sale_con_tasa_nula_para_el_grafico(client, datos, supervisor):
    nueva = crear_receta("R-10", 175, 195)
    respuesta = client.get(reverse("reportes:comparar"), {"recetas": [datos["r06"].pk, nueva.pk]})
    assert respuesta.context["grafico"]["tasas"] == [66.7, None]
    assert "Sin inspecciones evaluadas" in respuesta.content.decode()


@pytest.mark.parametrize("cantidad", [1, 9])
def test_comparar_exige_entre_2_y_8_recetas(client, datos, supervisor, cantidad):
    for n in range(10):
        crear_receta(f"X-{n:02d}")
    ids = list(Receta.objects.values_list("pk", flat=True)[:cantidad])
    respuesta = client.get(reverse("reportes:comparar"), {"recetas": ids})
    assert "Elige entre 2 y 8 recetas." in respuesta.content.decode()
    assert "grafico-tasa" not in respuesta.content.decode()


def test_comparar_respeta_el_periodo(client, datos, supervisor):
    respuesta = client.get(reverse("reportes:comparar"), {
        "recetas": [datos["r06"].pk, datos["r08"].pk], "desde": "2026-11-11", "hasta": "2026-11-11",
    })
    assert respuesta.context["grafico"]["aprobadas"] == [0, 1]


def test_los_codigos_de_receta_se_escapan_en_la_pagina_y_en_el_json(client, datos, supervisor):
    rara = crear_receta("<SCRIPT>ALERT(1)</SCRIPT>")
    respuesta = client.get(reverse("reportes:comparar"), {"recetas": [datos["r06"].pk, rara.pk]})
    contenido = respuesta.content.decode()
    assert "<SCRIPT>ALERT" not in contenido


# ---------- Archivos estáticos ----------

@pytest.mark.parametrize("ruta", ["js/chart.umd.min.js", "js/comparar.js"])
def test_chart_js_y_su_script_estan_en_el_proyecto_sin_depender_de_un_cdn(ruta):
    assert finders.find(ruta) is not None


def test_comparar_no_carga_scripts_de_internet(client, datos, supervisor):
    ids = [datos["r06"].pk, datos["r08"].pk]
    contenido = client.get(reverse("reportes:comparar"), {"recetas": ids}).content.decode()
    assert not re.search(r'<script[^>]+src="https?://', contenido)
