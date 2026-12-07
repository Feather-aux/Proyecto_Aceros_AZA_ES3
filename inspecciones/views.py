"""Vistas de trazabilidad de lote, exportación e indicadores (módulos 11 y 12).

Cubre CU-06 a CU-09 · RF-15 a RF-18 · SC-01 (RF-24 a RF-26, por operador). Todas son solo para Supervisor
y Administrador:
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

from auditoria.servicios import AccionAuditoria, registrar
from monitoreo import selectores
from monitoreo.forms import FiltroHistorialForm
from monitoreo.turnos import turno_actual, turno_en_curso
from usuarios.models import Rol
from usuarios.permisos import SUPERVISION, rol_requerido

from .consultas import (
    LIMITE_LOTES,
    MOSTRAR_OPCIONES,
    MOSTRAR_TODO,
    MUESTRA_MINIMA,
    IndicadoresDelOperador,
    IndicadorService,
    TrazabilidadService,
)
from .exportacion import escribir_csv, escribir_csv_operadores, generar_pdf
from .forms import CompararForm, CompararOperadoresForm, MesForm, PeriodoForm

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
            "turnos": lote.asignaciones.order_by("inicio", "id"),  # SC-01: quién estuvo a cargo y cuándo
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
        rango=rango, **{k: datos.get(k) for k in ("desde", "hasta", "lote", "receta", "estado", "operador")}
    )
    textos = []
    if datos.get("desde"):
        textos.append(f"Desde: {datos['desde']:%d-%m-%Y}")
    if datos.get("hasta"):
        textos.append(f"Hasta: {datos['hasta']:%d-%m-%Y}")
    for clave, etiqueta in (("lote", "Lote"), ("receta", "Receta"), ("estado", "Estado")):
        if datos.get(clave):
            textos.append(f"{etiqueta}: {datos[clave]}")
    if datos.get("operador"):
        textos.append(f"Operador: {datos['operador'].nombre_completo}")
    if rango:
        textos.append(f"Solo el turno actual ({nombre_turno})")
    return consulta, textos, formulario


def _filtros_invalidos(request):
    """Filtros con errores: se vuelve al historial con los mismos filtros, que muestra qué está mal."""
    messages.error(request, "No se pudo exportar: revisa los filtros del historial.")
    return redirect(f"{reverse('monitoreo:historial')}?{request.GET.urlencode()}")


def _registrar_exportacion(request, formato, filas, filtros, entidad="inspeccion"):
    """Deja constancia de quién exportó qué: en el log del servidor y en la bitácora de auditoría.

    SC-01: la acción «Exportación» (auditoria 0005) deja el registro inmutable de RF-20, que importa
    sobre todo en los indicadores por operador, que son datos personales de trabajadores.
    """
    logger.info(
        "Exportación %s por %s (%s): %s filas; filtros: %s",
        formato, request.user.email, request.user.rol.nombre, filas, "; ".join(filtros) or "ninguno",
    )
    registrar(request.user, AccionAuditoria.EXPORTACION, entidad,
              despues={"formato": formato, "filas": filas, "filtros": filtros}, request=request)


def _registrar_consulta_de_operadores(request, consulta, desde, hasta, operadores=None):
    """HU16 · RNF-14: los indicadores por operador son datos personales; cada consulta queda auditada.

    Se guarda quién consultó, qué pantalla, el período y (en la comparación) a quiénes comparó.
    """
    detalle = {
        "consulta": consulta,
        "desde": f"{desde:%d-%m-%Y}" if desde else "inicio del historial",
        "hasta": f"{hasta:%d-%m-%Y}" if hasta else "hoy",
    }
    if operadores is not None:
        detalle["operadores"] = ", ".join(o.nombre_completo for o in operadores)
    registrar(request.user, AccionAuditoria.CONSULTA, "operador", despues=detalle, request=request)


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

def _evolucion_para_pantalla(evolucion):
    """Prepara IndicadorService.evolucion() para la plantilla: datos del gráfico y la tabla equivalente."""
    if evolucion is None:
        return None
    filas = [
        {"etiqueta": etiqueta, "celdas": [
            {"angulo": serie["angulos"][i], "tasa": serie["tasas"][i], "inspecciones": serie["inspecciones"][i]}
            for serie in evolucion["series"]
        ]}
        for i, etiqueta in enumerate(evolucion["etiquetas"])
    ]
    return {"granularidad": evolucion["granularidad"], "series": evolucion["series"],
            "filas": filas, "grafico": evolucion}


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
        "por_operador": IndicadorService.por_operador(desde, hasta),  # SC-01
        "evolucion": _evolucion_para_pantalla(IndicadorService.evolucion(desde, hasta)),  # HU06
        "muestra_minima": MUESTRA_MINIMA,
        "qs": request.GET.urlencode(),
        "hay_datos": True,
    })
    # La página incluye la tabla «Por operador» (datos personales): la consulta queda en la auditoría.
    _registrar_consulta_de_operadores(request, "Indicadores por operador", desde, hasta)
    return render(request, "inspecciones/indicadores.html", contexto)


@rol_requerido(*SUPERVISION)
@require_GET
@never_cache
def exportar_operadores_csv(request):
    """SC-01 (RF-26): CSV de indicadores por operador del período. Queda en la auditoría."""
    formulario = PeriodoForm(request.GET or None)
    if formulario.is_bound and not formulario.is_valid():
        messages.error(request, "No se pudo exportar: revisa las fechas del período.")
        return redirect(f"{reverse('reportes:indicadores')}?{request.GET.urlencode()}")
    desde = formulario.cleaned_data.get("desde") if formulario.is_bound else None
    hasta = formulario.cleaned_data.get("hasta") if formulario.is_bound else None
    filas = IndicadorService.por_operador(desde, hasta)
    respuesta = HttpResponse(content_type="text/csv; charset=utf-8")
    nombre = f"indicadores_por_operador_{timezone.localtime():%Y%m%d_%H%M}.csv"
    respuesta["Content-Disposition"] = f'attachment; filename="{nombre}"'
    escritas = escribir_csv_operadores(respuesta, filas, desde=desde, hasta=hasta)
    filtros = [texto for texto in (desde and f"Desde: {desde:%d-%m-%Y}", hasta and f"Hasta: {hasta:%d-%m-%Y}") if texto]
    _registrar_exportacion(request, "CSV indicadores por operador", escritas, filtros, entidad="operador")
    return respuesta


@rol_requerido(*SUPERVISION)
def comparar_operadores(request):
    """SC-01 (RF-25): compara la tasa de 2 a 8 operadores contra lo esperado según sus recetas."""
    formulario = CompararOperadoresForm(request.GET or None)
    contexto = {"formulario": formulario, "muestra_minima": MUESTRA_MINIMA}
    if formulario.is_bound and formulario.is_valid():
        datos = formulario.cleaned_data
        filas = IndicadorService.por_operador(datos["desde"], datos["hasta"], operadores=datos["operadores"])
        _registrar_consulta_de_operadores(request, "Comparación de operadores", datos["desde"], datos["hasta"],
                                          operadores=datos["operadores"])
        contexto.update({
            "filas": filas,
            "grafico": {  # lo lee static/js/comparar_operadores.js con json_script
                "etiquetas": [f["nombre"] for f in filas],
                "tasas": [None if f["tasa"] is None else float(f["tasa"]) for f in filas],
                "esperadas": [None if f["esperada"] is None else float(f["esperada"]) for f in filas],
                "minimos": [None if f["rango"] is None else float(f["rango"][0]) for f in filas],
                "maximos": [None if f["rango"] is None else float(f["rango"][1]) for f in filas],
                "suficientes": [f["suficiente"] for f in filas],
            },
        })
    return render(request, "inspecciones/comparar_operadores.html", contexto)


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
            # HU06: curvas superpuestas de las recetas elegidas en el tiempo.
            "evolucion": _evolucion_para_pantalla(
                IndicadorService.evolucion(datos["desde"], datos["hasta"], recetas=datos["recetas"])),
        })
    return render(request, "inspecciones/comparar.html", contexto)


# ---------------------------------------------------------------------------
# Mis indicadores (HU16 · observación 11): el Operador ve solo lo suyo
# ---------------------------------------------------------------------------

@rol_requerido(Rol.OPERADOR)
def mis_indicadores(request):
    """Indicadores del Operador que consulta: su turno en curso y el mes elegido (por defecto, el actual).

    No recibe el id de nadie: siempre muestra los de request.user, así nadie ve los de otra persona.
    No se audita: es la persona viendo sus propios datos (RNF-14 audita las consultas sobre otros).
    """
    formulario = MesForm(request.GET)  # siempre ligado: sin «mes» vale el mes actual
    turno = turno_en_curso(request.user)
    contexto = {"formulario": formulario, "muestra_minima": MUESTRA_MINIMA,
                "mes_maximo": f"{timezone.localdate():%Y-%m}",
                "turno": IndicadoresDelOperador.del_turno(turno) if turno else None}
    if formulario.is_valid():
        primero = formulario.cleaned_data["mes"]
        contexto.update({
            "mes": primero,
            "del_mes": IndicadoresDelOperador.del_periodo(request.user, primero, MesForm.ultimo_dia(primero)),
        })
    return render(request, "inspecciones/mis_indicadores.html", contexto)
