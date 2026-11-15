"""Vistas de trazabilidad de lote, exportación e indicadores (módulos 11 y 12).

Cubre CU-06 a CU-09 · RF-15 a RF-18. Todas son solo para Supervisor y Administrador:
el Operador solo ve su turno en el historial (CU-05) y estas pantallas muestran toda la planta.
Las vistas son delgadas: consultan en consultas.py y exportan con exportacion.py.
"""

import logging

from django.contrib import messages
from django.core.paginator import Paginator
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from monitoreo import selectores
from monitoreo.forms import FiltroHistorialForm
from monitoreo.turnos import turno_actual
from usuarios.permisos import SUPERVISION, rol_requerido

from .consultas import (
    LIMITE_LOTES,
    MOSTRAR_OPCIONES,
    MOSTRAR_TODO,
    IndicadorService,
    TrazabilidadService,
)
from .exportacion import escribir_csv, generar_pdf
from .forms import CompararForm, PeriodoForm

logger = logging.getLogger("inspecciones.exportaciones")

POR_PAGINA = 50


# ---------------------------------------------------------------------------
# Trazabilidad de lote (CU-08)
# ---------------------------------------------------------------------------

@rol_requerido(*SUPERVISION)
def trazabilidad(request, pk=None):
    """Línea de tiempo de un lote: eventos, inspecciones y alertas en orden cronológico."""
    elegido = pk if pk is not None else request.GET.get("lote", "")
    lote = TrazabilidadService.lotes_para_elegir().filter(pk=elegido).first() if str(elegido).isdigit() else None
    if pk is not None and lote is None:
        raise Http404

    contexto = {
        "lotes": TrazabilidadService.lotes_para_elegir(),
        "lote": lote,
        "opciones": MOSTRAR_OPCIONES,
    }
    if lote is not None:
        mostrar = request.GET.get("mostrar", MOSTRAR_TODO)
        if mostrar not in MOSTRAR_OPCIONES:
            mostrar = MOSTRAR_TODO
        entradas = TrazabilidadService.linea_de_tiempo(lote, mostrar)
        pagina = Paginator(entradas, POR_PAGINA).get_page(request.GET.get("pagina"))
        sin_pagina = request.GET.copy()
        sin_pagina.pop("pagina", None)
        contexto.update({
            "mostrar": mostrar,
            "resumen": TrazabilidadService.resumen(lote),
            "pagina": pagina,
            "entradas": pagina.object_list,
            "total": pagina.paginator.count,
            "qs": sin_pagina.urlencode(),
        })
    return render(request, "inspecciones/trazabilidad.html", contexto)


# ---------------------------------------------------------------------------
# Exportación CSV y PDF del historial filtrado (CU-09)
# ---------------------------------------------------------------------------

def _historial_filtrado(request):
    """El mismo historial que ve el usuario (mismos filtros que /monitoreo/historial/).

    Devuelve (consulta, textos de filtros, formulario); consulta es None si los filtros son inválidos.
    """
    formulario = FiltroHistorialForm(request.GET)
    if not formulario.is_valid():
        return None, [], formulario
    datos = formulario.cleaned_data
    rango = None
    nombre_turno = None
    if datos.get("solo_turno"):
        # Una sola llamada: el texto del filtro nombra exactamente el turno que se filtró,
        # aunque la exportación caiga justo en un cambio de turno (06:00, 14:00, 22:00).
        nombre_turno, inicio, fin = turno_actual()
        rango = (inicio, fin)
    consulta = selectores.historial(
        rango=rango, **{k: datos.get(k) for k in ("desde", "hasta", "lote", "receta", "estado")}
    )
    textos = []
    if datos.get("desde"):
        textos.append(f"Desde: {datos['desde']:%d-%m-%Y}")
    if datos.get("hasta"):
        textos.append(f"Hasta: {datos['hasta']:%d-%m-%Y}")
    for clave, etiqueta in (("lote", "Lote"), ("receta", "Receta"), ("estado", "Estado")):
        if datos.get(clave):
            textos.append(f"{etiqueta}: {datos[clave]}")
    if rango:
        textos.append(f"Solo el turno actual ({nombre_turno})")
    return consulta, textos, formulario


def _filtros_invalidos(request):
    """Filtros con errores: se vuelve al historial con los mismos filtros, que muestra qué está mal."""
    messages.error(request, "No se pudo exportar: revisa los filtros del historial.")
    return redirect(f"{reverse('monitoreo:historial')}?{request.GET.urlencode()}")


def _registrar_exportacion(request, formato, filas, filtros):
    """Deja constancia en el log del servidor de quién exportó qué.

    No va a la bitácora de auditoría (RF-20) porque esa tabla solo admite las acciones que define
    su dueño (Gustavo); si el equipo quiere la acción «Exportación», se agrega allí y esta es la
    única línea que cambia.
    """
    logger.info(
        "Exportación %s por %s (%s): %s filas; filtros: %s",
        formato, request.user.email, request.user.rol.nombre, filas, "; ".join(filtros) or "ninguno",
    )


def _nombre_archivo(extension):
    return f"historial_inspecciones_{timezone.localtime():%Y%m%d_%H%M}.{extension}"


@rol_requerido(*SUPERVISION)
@require_GET
@never_cache
def exportar_csv(request):
    consulta, filtros, _ = _historial_filtrado(request)
    if consulta is None:
        return _filtros_invalidos(request)
    respuesta = HttpResponse(content_type="text/csv; charset=utf-8")
    respuesta["Content-Disposition"] = f'attachment; filename="{_nombre_archivo("csv")}"'
    filas = escribir_csv(respuesta, consulta)
    _registrar_exportacion(request, "CSV", filas, filtros)
    return respuesta


@rol_requerido(*SUPERVISION)
@require_GET
@never_cache
def exportar_pdf(request):
    consulta, filtros, _ = _historial_filtrado(request)
    if consulta is None:
        return _filtros_invalidos(request)
    contenido, filas = generar_pdf(
        consulta, resumen=IndicadorService.conteos(consulta), filtros=filtros, usuario=request.user
    )
    respuesta = HttpResponse(contenido, content_type="application/pdf")
    respuesta["Content-Disposition"] = f'attachment; filename="{_nombre_archivo("pdf")}"'
    _registrar_exportacion(request, "PDF", filas, filtros)
    return respuesta


# ---------------------------------------------------------------------------
# Dashboard de indicadores y comparación de recetas (CU-06, CU-07)
# ---------------------------------------------------------------------------

@rol_requerido(*SUPERVISION)
def indicadores(request):
    """Tasa de aprobación por receta, por lote y por turno en un período."""
    formulario = PeriodoForm(request.GET or None)
    contexto = {"formulario": formulario, "limite_lotes": LIMITE_LOTES}
    if formulario.is_bound and not formulario.is_valid():
        return render(request, "inspecciones/indicadores.html", contexto)  # sin cifras engañosas
    desde = formulario.cleaned_data.get("desde") if formulario.is_bound else None
    hasta = formulario.cleaned_data.get("hasta") if formulario.is_bound else None
    contexto.update({
        "total": IndicadorService.totales(desde, hasta),
        "por_receta": IndicadorService.por_receta(desde, hasta),
        "por_lote": IndicadorService.por_lote(desde, hasta),
        "por_turno": IndicadorService.por_turno(desde, hasta),
        "hay_datos": True,
    })
    return render(request, "inspecciones/indicadores.html", contexto)


@rol_requerido(*SUPERVISION)
def comparar(request):
    """Compara la tasa de aprobación de 2 a 8 recetas, con gráfico (Chart.js) y tabla."""
    formulario = CompararForm(request.GET or None)
    contexto = {"formulario": formulario}
    if formulario.is_bound and formulario.is_valid():
        datos = formulario.cleaned_data
        filas = IndicadorService.comparar_recetas(datos["recetas"], datos["desde"], datos["hasta"])
        contexto.update({
            "filas": filas,
            # Lo que lee el gráfico (static/js/comparar.js) con json_script: sin JavaScript en línea.
            "grafico": {
                "etiquetas": [f["nombre"] for f in filas],
                "tasas": [None if f["tasa"] is None else float(f["tasa"]) for f in filas],
                "aprobadas": [f["aprobadas"] for f in filas],
                "rechazadas": [f["rechazadas"] for f in filas],
                "sin_receta": [f["sin_receta"] for f in filas],
            },
        })
    return render(request, "inspecciones/comparar.html", contexto)
