"""Vistas de la gestión de lotes (CU-14). Solo el Administrador (matriz RBAC).

Las vistas son delgadas: validan con el formulario, llaman al servicio (gestion.py)
y responden. Las reglas viven en el servicio y en la base de datos.
"""

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count, OuterRef, Subquery
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from usuarios.permisos import SOLO_ADMINISTRADOR, rol_requerido

from . import gestion
from .forms import FiltroLotes, FormularioNuevoLote
from .models import AsignacionTurno, Lote

LOTES_POR_PAGINA = 25
LOTES_LISTA_URL = "produccion:lista"
LOTE_DETALLE_URL = "produccion:detalle"


@rol_requerido(*SOLO_ADMINISTRADOR)
def lista(request):
    """Listado con búsqueda, filtros, cantidad de batches y paginación."""
    filtro = FiltroLotes(request.GET or None)
    # SC-01: quién está a cargo AHORA lo dice el turno abierto del lote (cambia con cada relevo),
    # no lote.usuario, que es solo el operador asignado al abrirlo. Subquery = una sola consulta.
    a_cargo = AsignacionTurno.objects.filter(lote=OuterRef("pk"), fin__isnull=True) \
                                     .values("operador__nombre_completo")[:1]
    # Con annotate (GROUP BY) el ordering de Meta se ignora: el orden se pide explícito.
    lotes = Lote.objects.annotate(cantidad_batches=Count("batches"), operador_actual=Subquery(a_cargo)) \
                        .order_by("-fecha_inicio", "-id")
    if filtro.is_valid():
        lotes = filtro.filtrar(lotes)
    pagina = Paginator(lotes, LOTES_POR_PAGINA).get_page(request.GET.get("pagina"))
    return render(request, "produccion/lista.html", {"filtro": filtro, "pagina": pagina})


@rol_requerido(*SOLO_ADMINISTRADOR)
def crear(request):
    if request.method == "POST":
        formulario = FormularioNuevoLote(request.POST)
        if formulario.is_valid():
            try:
                lote = gestion.crear_lote(**formulario.cleaned_data, por=request.user, request=request)
            except gestion.OperacionNoPermitida as error:
                formulario.add_error("receta", str(error))
            else:
                messages.success(request, f"Lote {lote.codigo} abierto en el turno {lote.turno}.")
                return redirect(LOTE_DETALLE_URL, pk=lote.pk)
    else:
        formulario = FormularioNuevoLote()
    return render(request, "produccion/formulario.html", {"formulario": formulario})


@rol_requerido(*SOLO_ADMINISTRADOR)
def detalle(request, pk):
    """Datos del lote, cantidad de batches y su bitácora de eventos (RF-15)."""
    lote = get_object_or_404(Lote.objects.select_related("usuario"), pk=pk)
    contexto = {
        "lote": lote,
        "cantidad_batches": lote.batches.count(),
        "eventos": lote.eventos.select_related("tipo", "usuario"),
        "turnos": lote.asignaciones.order_by("inicio", "id"),  # SC-01: quién estuvo a cargo y cuándo
    }
    return render(request, "produccion/detalle.html", contexto)


@rol_requerido(*SOLO_ADMINISTRADOR)
@require_POST
def cerrar(request, pk):
    lote = get_object_or_404(Lote, pk=pk)
    try:
        gestion.cerrar_lote(lote, por=request.user, request=request)
    except gestion.OperacionNoPermitida as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f"El lote {lote.codigo} quedó cerrado: ya no admite inspecciones nuevas.")
    return redirect(LOTE_DETALLE_URL, pk=lote.pk)


@rol_requerido(*SOLO_ADMINISTRADOR)
@require_POST
def eliminar(request, pk):
    lote = get_object_or_404(Lote, pk=pk)
    try:
        gestion.eliminar_lote(lote, por=request.user, request=request)
    except gestion.OperacionNoPermitida as error:
        messages.error(request, str(error))
        return redirect(LOTE_DETALLE_URL, pk=lote.pk)
    messages.success(request, f"El lote {lote.codigo} fue eliminado.")
    return redirect(LOTES_LISTA_URL)
