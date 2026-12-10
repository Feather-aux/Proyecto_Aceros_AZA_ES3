"""Exportación del historial filtrado a CSV y a PDF (CU-09 · RF-18).

Recibe el mismo QuerySet que muestra el historial (monitoreo.selectores.historial), así lo que se
exporta es exactamente lo que el usuario filtró en pantalla. No consulta nada por su cuenta.
"""

# bandit B406 avisa sobre leer XML ajeno. Aquí no se lee XML: escape() solo protege el texto del PDF.
import csv
from io import BytesIO
from xml.sax.saxutils import escape  # nosec B406

from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .consultas import formato_tasa

MAX_FILAS_PDF = 1000  # un PDF de miles de filas no se puede leer; para todo el detalle está el CSV
ENCABEZADOS = [
    "Fecha y hora", "Lote", "Batch", "Identificador", "Receta", "Ángulo (°)",
    "Límite mínimo (°)", "Límite máximo (°)", "Umbral de alerta (°)", "Estado", "Alerta",
    "Operador a cargo",  # SC-01
    "Código del batch (AZA)",  # Robotic Systems: «código que habla» (lote, receta, n.º, día y hora)
]
SIN_OPERADOR = "Sin operador asignado"
_PELIGROSOS = ("=", "+", "-", "@", "\t", "\r")  # Excel los interpreta como fórmula


def neutralizar(texto):
    """Evita la inyección de fórmulas en Excel: un texto que empieza con = + - @ se antepone con '."""
    texto = str(texto)
    return "'" + texto if texto.startswith(_PELIGROSOS) else texto


def _grados(valor):
    """Decimal('183.40') -> '183,40' (sin el símbolo °; la unidad va en el encabezado)."""
    return "" if valor is None else f"{valor:.2f}".replace(".", ",")


def fila_de(inspeccion):
    """Una inspección como lista de textos, en el orden de ENCABEZADOS."""
    alerta = getattr(inspeccion, "alerta", None)  # None si no generó alerta
    return [
        timezone.localtime(inspeccion.capturada_en).strftime("%d-%m-%Y %H:%M:%S"),
        neutralizar(inspeccion.batch.lote.codigo),
        neutralizar(inspeccion.batch.codigo_externo),
        neutralizar(inspeccion.id_externo),
        neutralizar(inspeccion.receta.codigo) if inspeccion.receta else "Sin receta asociada",
        _grados(inspeccion.angulo_grados),
        _grados(inspeccion.limite_min_aplicado),
        _grados(inspeccion.limite_max_aplicado),
        _grados(inspeccion.umbral_aplicado),
        inspeccion.estado.nombre,
        alerta.severidad.nombre if alerta else "",
        neutralizar(inspeccion.operador.nombre_completo) if inspeccion.operador_id else SIN_OPERADOR,
        neutralizar(inspeccion.batch.codigo),
    ]


def escribir_csv(destino, inspecciones):
    """Escribe el CSV en `destino` (una HttpResponse o cualquier archivo de texto) y devuelve las filas.

    Formato pensado para abrirse con doble clic en Excel en español: UTF-8 con BOM, separador «;»
    y coma decimal.
    """
    destino.write("﻿")
    escritor = csv.writer(destino, delimiter=";", lineterminator="\r\n")
    escritor.writerow(ENCABEZADOS)
    filas = 0
    for inspeccion in inspecciones.iterator(chunk_size=2000):  # sin cargar todo en memoria
        escritor.writerow(fila_de(inspeccion))
        filas += 1
    return filas


def _numero_de_pagina(lienzo, documento):
    lienzo.saveState()
    lienzo.setFont("Helvetica", 8)
    lienzo.drawRightString(documento.pagesize[0] - 1.5 * cm, 1 * cm, f"Página {documento.page}")
    lienzo.restoreState()


def generar_pdf(inspecciones, *, resumen, filtros, usuario, ahora=None):
    """Devuelve (bytes del PDF, filas incluidas).

    `resumen` es el diccionario de IndicadorService.conteos(); `filtros` es una lista de textos
    («Estado: Rechazado»). Se incluyen como máximo MAX_FILAS_PDF filas; si hay más, el PDF lo avisa.
    """
    ahora = timezone.localtime(ahora or timezone.now())
    estilos = getSampleStyleSheet()
    # Paragraph interpreta marcado (<b>, &): el texto de afuera se escapa siempre con escape().
    historia = [
        Paragraph("Aceros AZA · Historial de inspecciones", estilos["Title"]),
        Paragraph(
            f"Generado el {ahora:%d-%m-%Y %H:%M} por {escape(usuario.nombre_completo)} "
            f"({escape(usuario.rol.nombre)})",
            estilos["Normal"],
        ),
        Paragraph(
            "Filtros: " + (escape("; ".join(filtros)) if filtros else "ninguno (todo el historial)"),
            estilos["Normal"],
        ),
        Spacer(1, 0.4 * cm),
    ]

    cifras = [
        ["Total", "Aprobadas", "Rechazadas", "Sin receta", "Tasa de aprobación"],
        [resumen["total"], resumen["aprobadas"], resumen["rechazadas"], resumen["sin_receta"],
         formato_tasa(resumen["tasa"])],
    ]
    tabla_resumen = Table(cifras, hAlign="LEFT")
    tabla_resumen.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
    ]))
    historia += [tabla_resumen, Spacer(1, 0.4 * cm)]

    encabezados = ["Fecha y hora", "Lote", "Batch", "Receta", "Ángulo", "Límites", "Estado", "Alerta", "Operador"]
    datos = [encabezados]
    for inspeccion in inspecciones[:MAX_FILAS_PDF]:
        fila = fila_de(inspeccion)
        limites = "—" if not fila[6] else f"{fila[6]} – {fila[7]}"
        datos.append([fila[0], fila[1], fila[2], fila[4], formato_grados_pdf(fila[5]), limites, fila[9], fila[10],
                      fila[11]])
    incluidas = len(datos) - 1
    if incluidas == 0:
        historia.append(Paragraph("No hay inspecciones que coincidan con los filtros.", estilos["Normal"]))
    else:
        tabla = Table(datos, repeatRows=1, hAlign="LEFT")  # el encabezado se repite en cada página
        tabla.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.whitesmoke]),
            ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
            ("ALIGN", (4, 0), (4, -1), "RIGHT"),
        ]))
        historia.append(tabla)
    if resumen["total"] > incluidas:
        historia += [
            Spacer(1, 0.3 * cm),
            Paragraph(
                f"Se muestran las primeras {incluidas} de {resumen['total']} inspecciones. "
                "Para el detalle completo, exporta el CSV.",
                estilos["Italic"],
            ),
        ]

    buffer = BytesIO()
    documento = SimpleDocTemplate(
        buffer, pagesize=landscape(A4), title="Historial de inspecciones — Aceros AZA",
        author="Aceros AZA", leftMargin=1.5 * cm, rightMargin=1.5 * cm, topMargin=1.5 * cm, bottomMargin=1.8 * cm,
    )
    documento.build(historia, onFirstPage=_numero_de_pagina, onLaterPages=_numero_de_pagina)
    return buffer.getvalue(), incluidas


def formato_grados_pdf(texto):
    """'183,40' -> '183,40°' (la columna del PDF lleva la unidad en cada celda)."""
    return f"{texto}°" if texto else ""


ENCABEZADOS_OPERADORES = [
    "Operador", "Inspecciones", "Aprobadas", "Rechazadas", "Sin receta", "Tasa de aprobación (%)",
    "Rango probable mínimo (%)", "Rango probable máximo (%)", "Tasa esperada según sus recetas (%)",
    "Diferencia (puntos)", "Muestra suficiente", "Alertas", "Mediana de respuesta a alertas (min)",
]


def _numero(valor):
    """Decimal('66.7') -> '66,7'; None -> '' (coma decimal, como el CSV del historial)."""
    return "" if valor is None else f"{valor}".replace(".", ",")


def escribir_csv_operadores(destino, filas, *, desde=None, hasta=None):
    """CSV de indicadores por operador (SC-01, RF-26). `filas` viene de IndicadorService.por_operador().

    La primera línea indica el período, para que el archivo se entienda solo. Devuelve las filas escritas.
    """
    destino.write("\ufeff")
    escritor = csv.writer(destino, delimiter=";", lineterminator="\r\n")
    periodo = f"Período: {desde:%d-%m-%Y} a {hasta:%d-%m-%Y}" if desde and hasta else (
        f"Período: desde {desde:%d-%m-%Y}" if desde else (f"Período: hasta {hasta:%d-%m-%Y}" if hasta else
                                                         "Período: todo el historial"))
    escritor.writerow([periodo])
    escritor.writerow(ENCABEZADOS_OPERADORES)
    for fila in filas:
        rango = fila["rango"] or (None, None)
        es_operador = fila["operador_id"] is not None
        escritor.writerow([
            neutralizar(fila["nombre"]), fila["total"], fila["aprobadas"], fila["rechazadas"], fila["sin_receta"],
            _numero(fila["tasa"]), _numero(rango[0]), _numero(rango[1]),
            _numero(fila["esperada"]) if es_operador else "", _numero(fila["diferencia"]) if es_operador else "",
            ("Sí" if fila["suficiente"] else "No") if es_operador else "",
            fila["alertas"], _numero(fila["respuesta_min"]),
        ])
    return len(filas)
