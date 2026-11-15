"""Pruebas de la exportación a CSV y PDF (módulo 11): CU-09 · RF-18 · CP-22."""

import csv
import io

import pytest
from reportlab import rl_config

from inspecciones import exportacion
from inspecciones.consultas import IndicadorService
from inspecciones.exportacion import ENCABEZADOS, MAX_FILAS_PDF, escribir_csv, generar_pdf, neutralizar
from inspecciones.models import Inspeccion
from tests.datos_reportes import crear_inspeccion, crear_lote, crear_receta, crear_usuario
from usuarios.models import Rol

pytestmark = pytest.mark.django_db


def exportar(consulta=None):
    destino = io.StringIO()
    filas = escribir_csv(destino, consulta if consulta is not None else Inspeccion.objects.order_by("capturada_en"))
    texto = destino.getvalue()
    lectura = list(csv.reader(io.StringIO(texto.lstrip("﻿")), delimiter=";"))
    return filas, texto, lectura


@pytest.fixture
def datos():
    lote, batch = crear_lote("L-001", crear_receta("R-06", 170, 190), "2026-11-10 08:00")
    crear_inspeccion(batch, 180.5, "2026-11-10 08:00", id_externo="CAP-1")         # aprobada
    crear_inspeccion(batch, 150, "2026-11-10 08:01", id_externo="CAP-2")           # rechazada, alerta crítica
    crear_inspeccion(batch, 171, "2026-11-10 08:02", id_externo="CAP-3")           # aprobada, advertencia
    crear_inspeccion(batch, 180, "2026-11-10 08:03", id_externo="CAP-4", con_receta=False)
    return lote, batch


# ---------- Neutralizar ----------

@pytest.mark.parametrize("peligroso", ["=1+1", "+cmd", "-2+3", "@SUMA(A1)", "\tx", "\rx"])
def test_neutralizar_antepone_comilla_a_los_textos_que_excel_toma_por_formula(peligroso):
    assert neutralizar(peligroso) == "'" + peligroso


@pytest.mark.parametrize("normal", ["L-001", "R-06", "B-L-001", "CAP-0001", ""])
def test_neutralizar_no_toca_los_textos_normales(normal):
    assert neutralizar(normal) == normal


# ---------- CSV ----------

def test_el_csv_tiene_bom_encabezados_y_una_fila_por_inspeccion(datos):
    filas, texto, lectura = exportar()
    assert texto.startswith("﻿")                      # Excel reconoce las tildes
    assert filas == 4
    assert lectura[0] == ENCABEZADOS
    assert len(lectura) == 5
    assert all(len(f) == len(ENCABEZADOS) for f in lectura)


def test_el_csv_usa_coma_decimal_hora_de_santiago_y_estado_de_cada_fila(datos):
    _, _, lectura = exportar()
    aprobada = dict(zip(ENCABEZADOS, lectura[1], strict=True))
    assert aprobada["Fecha y hora"] == "10-11-2026 08:00:00"
    assert aprobada["Lote"] == "L-001"
    assert aprobada["Batch"] == "B-L-001"
    assert aprobada["Identificador"] == "CAP-1"
    assert aprobada["Receta"] == "R-06"
    assert aprobada["Ángulo (°)"] == "180,50"
    assert (aprobada["Límite mínimo (°)"], aprobada["Límite máximo (°)"]) == ("170,00", "190,00")
    assert aprobada["Umbral de alerta (°)"] == "2,00"
    assert aprobada["Estado"] == "Aprobado"
    assert aprobada["Alerta"] == ""


def test_el_csv_incluye_la_severidad_de_la_alerta(datos):
    _, _, lectura = exportar()
    alertas = [dict(zip(ENCABEZADOS, f, strict=True))["Alerta"] for f in lectura[1:]]
    assert alertas == ["", "Crítica", "Advertencia", ""]


def test_una_inspeccion_sin_receta_sale_con_limites_vacios(datos):
    _, _, lectura = exportar()
    sin = dict(zip(ENCABEZADOS, lectura[4], strict=True))
    assert sin["Estado"] == "Sin receta"
    assert sin["Receta"] == "Sin receta asociada"
    assert (sin["Límite mínimo (°)"], sin["Límite máximo (°)"]) == ("", "")


def test_el_csv_exporta_solo_lo_que_se_le_entrega(datos):
    solo_rechazadas = Inspeccion.objects.filter(estado__nombre="Rechazado")
    filas, _, lectura = exportar(solo_rechazadas)
    assert filas == 1
    assert dict(zip(ENCABEZADOS, lectura[1], strict=True))["Identificador"] == "CAP-2"


def test_csv_sin_filas_tiene_solo_encabezados():
    filas, _, lectura = exportar()
    assert filas == 0
    assert lectura == [ENCABEZADOS]


def test_el_csv_neutraliza_formulas_en_codigos_escritos_por_una_persona():
    _, batch = crear_lote("=CMD", crear_receta("R-06"), "2026-11-10 08:00")
    crear_inspeccion(batch, 180, "2026-11-10 08:00", id_externo="+X")
    _, _, lectura = exportar()
    fila = dict(zip(ENCABEZADOS, lectura[1], strict=True))
    assert fila["Lote"] == "'=CMD"
    assert fila["Identificador"] == "'+X"


class ConsultaFalsa:
    """Solo ofrece iterator(): si el CSV pidiera otra cosa (len, índices), la prueba fallaría."""

    def __init__(self, filas):
        self.filas, self.chunk_size = filas, None

    def iterator(self, chunk_size):
        self.chunk_size = chunk_size
        return iter(self.filas)


def test_el_csv_lee_las_filas_por_bloques_sin_cargarlas_todas_en_memoria(datos):
    consulta = ConsultaFalsa(list(Inspeccion.objects.order_by("capturada_en")))
    destino = io.StringIO()
    assert escribir_csv(destino, consulta) == 4
    assert consulta.chunk_size == 2000


# ---------- PDF ----------

def pdf_de(consulta=None, filtros=(), usuario=None):
    consulta = consulta if consulta is not None else Inspeccion.objects.order_by("capturada_en")
    usuario = usuario or crear_usuario(Rol.SUPERVISOR)
    return generar_pdf(consulta, resumen=IndicadorService.conteos(consulta), filtros=list(filtros), usuario=usuario)


def test_el_pdf_es_un_pdf_valido_con_las_filas(datos):
    contenido, filas = pdf_de(filtros=["Estado: Rechazado"])
    assert contenido.startswith(b"%PDF-")
    assert contenido.rstrip().endswith(b"%%EOF")
    assert filas == 4


def test_pdf_sin_filas_tambien_se_genera():
    contenido, filas = pdf_de()
    assert contenido.startswith(b"%PDF-")
    assert filas == 0


def test_el_pdf_no_interpreta_marcado_de_los_filtros_ni_del_usuario(datos):
    # <b> sin cerrar rompería un Paragraph si no se escapara.
    usuario = crear_usuario(Rol.SUPERVISOR, "raro@aza.cl")
    usuario.nombre_completo = "Ana <b>& Cía"
    contenido, _ = pdf_de(filtros=["Lote: <b>L-001 & <i>"], usuario=usuario)
    assert contenido.startswith(b"%PDF-")


def test_el_pdf_se_corta_en_el_maximo_de_filas_y_lo_avisa(datos, monkeypatch):
    monkeypatch.setattr(exportacion, "MAX_FILAS_PDF", 2)
    monkeypatch.setattr(rl_config, "pageCompression", 0)   # así el texto del PDF se puede buscar
    contenido, filas = pdf_de()
    assert filas == 2
    assert "Se muestran las primeras 2 de 4 inspecciones" in contenido.decode("latin-1")


def test_el_maximo_real_de_filas_del_pdf():
    assert MAX_FILAS_PDF == 1000


def test_las_filas_del_pdf_coinciden_con_las_del_csv(datos):
    consulta = Inspeccion.objects.order_by("capturada_en")
    _, filas = pdf_de(consulta)
    filas_csv, _, _ = exportar(consulta)
    assert filas == filas_csv == 4


def test_el_pdf_menciona_los_filtros_y_los_totales(datos, monkeypatch):
    monkeypatch.setattr(rl_config, "pageCompression", 0)
    contenido, _ = pdf_de(filtros=["Estado: Rechazado"])
    texto = contenido.decode("latin-1")
    assert "Historial de inspecciones" in texto
    assert "Estado: Rechazado" in texto
    assert "66,7 %" in texto            # 2 aprobadas de 3 evaluadas
