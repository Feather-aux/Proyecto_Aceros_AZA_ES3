"""Vistas de los turnos de operador (SC-01 · RF-21, RF-23, RF-27).

- El Operador toma a cargo un lote abierto y entrega su turno desde «Monitoreo en curso».
- El Supervisor y el Administrador ven quién está a cargo de cada lote, asignan operadores, cierran
  turnos olvidados, consultan el historial de turnos y registran turnos pasados.
Las reglas viven en asignaciones.py; aquí solo se valida, se llama al servicio y se responde.
"""

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from alertas.utiles import destino_seguro
from usuarios.permisos import SUPERVISION, TODOS, rol_requerido

from . import asignaciones
from .forms import FiltroTurnos, FormularioAsignarOperador, FormularioTurnoRetroactivo
from .models import AsignacionTurno, Lote

TURNOS_POR_PAGINA = 25
TURNOS_URL = "produccion:turnos"


def _hora(momento):
    return timezone.localtime(momento).strftime("%H:%M")


@rol_requerido(*TODOS)
@require_POST
def tomar(request, pk):
    """El Operador queda a cargo del lote desde ahora (si otro lo tenía, lo releva)."""
    lote = get_object_or_404(Lote, pk=pk)
    try:
        turno = asignaciones.iniciar_turno(lote, request.user, por=request.user, request=request)
    except asignaciones.OperacionNoPermitida as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f"Quedaste a cargo del lote {lote.codigo} desde las {_hora(turno.inicio)}.")
    return redirect(destino_seguro(request, reverse("monitoreo:en_curso")))


@rol_requerido(*TODOS)
@require_POST
def entregar(request, pk):
    """El Operador entrega su turno; un Supervisor o Administrador cierra uno olvidado."""
    turno = get_object_or_404(AsignacionTurno, pk=pk)
    try:
        asignaciones.entregar_turno(turno, por=request.user, request=request)
    except asignaciones.OperacionNoPermitida as error:
        messages.error(request, str(error))
    else:
        if turno.operador_id == request.user.pk:
            messages.success(request, f"Entregaste el lote {turno.lote.codigo} a las {_hora(turno.fin)}.")
        else:
            messages.success(
                request, f"Se cerró el turno de {turno.operador.nombre_completo} en el lote {turno.lote.codigo}.",
            )
    return redirect(destino_seguro(request, reverse("monitoreo:en_curso")))


@rol_requerido(*SUPERVISION)
@require_POST
def asignar(request, pk):
    """Un Supervisor o Administrador deja a un operador a cargo del lote desde ahora."""
    lote = get_object_or_404(Lote, pk=pk)
    formulario = FormularioAsignarOperador(request.POST)
    if not formulario.is_valid():
        messages.error(request, "Elige un operador activo para asignar el lote.")
        return redirect(TURNOS_URL)
    operador = formulario.cleaned_data["operador"]
    try:
        asignaciones.iniciar_turno(lote, operador, por=request.user, request=request)
    except asignaciones.OperacionNoPermitida as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f"{operador.nombre_completo} quedó a cargo del lote {lote.codigo}.")
    return redirect(TURNOS_URL)


@rol_requerido(*SUPERVISION)
def lista(request):
    """Quién está a cargo de cada lote abierto y el historial de turnos, con filtros."""
    filtro = FiltroTurnos(request.GET or None)
    turnos = AsignacionTurno.objects.annotate(cantidad_inspecciones=Count("inspecciones")).order_by("-inicio", "-id")
    if filtro.is_bound and filtro.is_valid():
        turnos = filtro.filtrar(turnos)
    elif filtro.is_bound:
        turnos = turnos.none()
    pagina = Paginator(turnos, TURNOS_POR_PAGINA).get_page(request.GET.get("pagina"))
    sin_pagina = request.GET.copy()
    sin_pagina.pop("pagina", None)
    return render(request, "produccion/turnos.html", {
        "abiertos": asignaciones.lotes_abiertos_con_turno(),
        "operadores": FormularioAsignarOperador.base_fields["operador"].queryset.all(),
        "filtro": filtro,
        "pagina": pagina,
        "qs": sin_pagina.urlencode(),
        "horas_turno_largo": asignaciones.HORAS_TURNO_LARGO,
    })


@rol_requerido(*SUPERVISION)
def retroactivo(request):
    """RF-27: registra un turno que no se marcó y le atribuye las inspecciones sin operador de ese horario."""
    if request.method == "POST":
        formulario = FormularioTurnoRetroactivo(request.POST)
        if formulario.is_valid():
            datos = formulario.cleaned_data
            try:
                _turno, atribuidas = asignaciones.registrar_turno_retroactivo(
                    datos["lote"], datos["operador"], datos["inicio"], datos["fin"], por=request.user, request=request,
                )
            except asignaciones.OperacionNoPermitida as error:
                formulario.add_error(None, str(error))
            else:
                operador, lote = datos["operador"].nombre_completo, datos["lote"].codigo
                messages.success(
                    request, f"Turno registrado: {operador} en el lote {lote}. "
                             f"Se le atribuyeron {atribuidas} inspección(es) que estaban sin operador.",
                )
                return redirect(TURNOS_URL)
    else:
        formulario = FormularioTurnoRetroactivo(initial={"lote": request.GET.get("lote")})
    return render(request, "produccion/turno_retroactivo.html", {"formulario": formulario})
