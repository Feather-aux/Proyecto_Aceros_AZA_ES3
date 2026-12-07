"""Vistas de monitoreo en curso e historial (módulo 7).

Cubre CU-03 y CU-05 · RF-11, RF-13, RF-14 · RNF-05.
Las vistas son delgadas: consultan en selectores.py y presentan con presentacion.py.
"""

from django.core.paginator import Paginator
from django.http import Http404, JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.cache import never_cache

from alertas.utiles import destino_seguro
from inspecciones.consultas import IndicadorService
from inspecciones.models import Inspeccion
from produccion.asignaciones import lotes_abiertos_con_turno
from usuarios.permisos import TODOS, es_operador, rol_requerido

from . import selectores
from .forms import FiltroHistorialForm
from .presentacion import resumen
from .turnos import solo_lo_propio, turno_actual, turno_en_curso

POR_PAGINA = 25
# RF-11: el resultado nuevo debe verse en menos de 3 s. En el peor caso llega justo después de
# una consulta y se ve en la siguiente: demora = intervalo + tiempo de respuesta. Con 3 s ese
# peor caso pasaba de 3 s (observación 14 del docente); con 2 s queda 1 s para la respuesta.
REFRESCO_MS = 2000


def _lote_elegido(request):
    """Lote abierto elegido en el selector (?lote=ID), o None para 'todos'.

    D-16: si un Operador entra sin elegir, parte viendo el lote de su turno en curso.
    """
    pk = request.GET.get("lote", "")
    if "lote" not in request.GET and es_operador(request.user):
        turno = turno_en_curso(request.user)
        return turno.lote if turno else None
    return selectores.lotes_abiertos().filter(pk=pk).first() if pk.isdigit() else None


def _datos_ultimo(lote, usuario):
    inspeccion = selectores.ultima_inspeccion(lote)
    if inspeccion is None:
        return None
    datos = resumen(inspeccion)
    # D-16: el enlace «Ver detalle» solo aparece si el usuario puede abrir ese detalle.
    datos["ver_detalle"] = solo_lo_propio(Inspeccion.objects.filter(pk=inspeccion.pk), usuario).exists()
    return datos


def _panel_turnos(usuario):
    """SC-01: lotes abiertos con su operador a cargo. Para el propio turno, sus cifras hasta ahora."""
    filas = lotes_abiertos_con_turno()
    for fila in filas:
        asignacion = fila["asignacion"]
        fila["propia"] = asignacion is not None and asignacion.operador_id == usuario.pk
        if fila["propia"]:
            fila["resumen"] = IndicadorService.conteos(Inspeccion.objects.filter(asignacion=asignacion))
    return filas


@rol_requerido(*TODOS)
def en_curso(request):
    """CU-03: último resultado del lote en producción, con refresco automático."""
    lote = _lote_elegido(request)
    # Siempre con ?lote= (vacío = todos): así el refresco no vuelve al lote del turno por su cuenta (D-16).
    url_datos = reverse("monitoreo:ultimo_json") + f"?lote={lote.pk if lote else ''}"
    return render(request, "monitoreo/en_curso.html", {
        "turnos": _panel_turnos(request.user),
        "operador": es_operador(request.user),
        "ultimo": _datos_ultimo(lote, request.user),
        "lotes": selectores.lotes_abiertos(),
        "lote": lote,
        "url_datos": url_datos,
        "refresco_ms": REFRESCO_MS,
        "refresco_s": REFRESCO_MS // 1000,
    })


@rol_requerido(*TODOS)
@never_cache
def ultimo_json(request):
    """Datos para el refresco automático. Siempre responde JSON."""
    datos = _datos_ultimo(_lote_elegido(request), request.user)
    if datos is None:
        return JsonResponse({"hay_datos": False})
    datos["url_detalle"] = reverse("monitoreo:detalle", args=[datos["id"]]) if datos["ver_detalle"] else None
    return JsonResponse({"hay_datos": True, **datos})


@rol_requerido(*TODOS)
def historial(request):
    """CU-05: historial con filtros combinados y paginación."""
    operador = es_operador(request.user)
    formulario = FiltroHistorialForm(request.GET or None)
    valido = formulario.is_bound and formulario.is_valid()
    filtros = {}
    if valido:
        filtros = {k: formulario.cleaned_data.get(k) for k in ("desde", "hasta", "lote", "receta", "estado")}
        if not operador:  # el Operador ya ve solo su turno; el filtro por operador es de supervisión
            filtros["operador"] = formulario.cleaned_data.get("operador")
    rango = None  # «Solo el turno actual» de supervisión: el horario de planta
    if not operador and valido and formulario.cleaned_data.get("solo_turno"):
        _, inicio, fin = turno_actual()
        rango = (inicio, fin)

    # D-16: el Operador ve solo sus inspecciones del turno en curso; supervisión ve todo.
    consulta = solo_lo_propio(selectores.historial(rango=rango, **filtros), request.user)
    if formulario.is_bound and not valido:
        consulta = consulta.none()  # filtros con errores: no se muestra nada engañoso
    pagina = Paginator(consulta, POR_PAGINA).get_page(request.GET.get("pagina"))
    filas = [resumen(inspeccion) for inspeccion in pagina.object_list]

    sin_pagina = request.GET.copy()
    sin_pagina.pop("pagina", None)
    nombre_turno = turno_actual()[0]  # para la etiqueta «Solo el turno actual (Mañana)» de supervisión
    return render(request, "monitoreo/historial.html", {
        "formulario": formulario,
        "pagina": pagina,
        "filas": filas,
        "total": pagina.paginator.count,
        "operador": operador,
        "mi_turno": turno_en_curso(request.user) if operador else None,
        "turno": nombre_turno,
        "qs": sin_pagina.urlencode(),
        "volver": request.get_full_path(),
    })


@rol_requerido(*TODOS)
def detalle(request, pk):
    """Detalle de una inspección. Un Operador solo abre las de su turno en curso (D-16)."""
    inspeccion = solo_lo_propio(selectores.inspeccion_por_id(pk), request.user).first()
    if inspeccion is None:
        raise Http404
    alerta = getattr(inspeccion, "alerta", None)
    return render(request, "monitoreo/detalle.html", {
        "i": resumen(inspeccion, alerta),
        "alerta": alerta,
        "turno": inspeccion.asignacion,  # SC-01: horario del operador a cargo
        "volver": destino_seguro(request, reverse("monitoreo:historial")),
    })
