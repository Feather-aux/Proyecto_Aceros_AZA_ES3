"""Vistas de la gestión de recetas (CU-10). Solo el Administrador (matriz RBAC).

Las vistas son delgadas: validan con el formulario, llaman al servicio (gestion.py)
y responden. Las reglas viven en el servicio y en la base de datos.
"""

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from usuarios.permisos import SOLO_ADMINISTRADOR, rol_requerido

from . import gestion
from .forms import FiltroRecetas, FormularioNuevaReceta, FormularioReceta
from .models import Receta

RECETAS_POR_PAGINA = 25
RECETAS_LISTA_URL = "recetas:lista"


@rol_requerido(*SOLO_ADMINISTRADOR)
def lista(request):
    """Listado con búsqueda, filtro por estado, cantidad de lotes y paginación."""
    filtro = FiltroRecetas(request.GET or None)
    # Con annotate (GROUP BY) Django ignora el ordering de Meta: el orden se pide explícito.
    recetas = Receta.objects.annotate(cantidad_lotes=Count("lotes")).order_by("codigo")
    if filtro.is_valid():
        recetas = filtro.filtrar(recetas)
    pagina = Paginator(recetas, RECETAS_POR_PAGINA).get_page(request.GET.get("pagina"))
    return render(request, "recetas/lista.html", {"filtro": filtro, "pagina": pagina})


@rol_requerido(*SOLO_ADMINISTRADOR)
def crear(request):
    if request.method == "POST":
        formulario = FormularioNuevaReceta(request.POST)
        if formulario.is_valid():
            receta = gestion.crear_receta(**formulario.cleaned_data, por=request.user, request=request)
            messages.success(request, f"Receta {receta.codigo} creada.")
            return redirect(RECETAS_LISTA_URL)
    else:
        formulario = FormularioNuevaReceta()
    return render(request, "recetas/formulario.html", {"formulario": formulario, "receta": None})


@rol_requerido(*SOLO_ADMINISTRADOR)
def editar(request, pk):
    receta = get_object_or_404(Receta, pk=pk)
    if request.method == "POST":
        formulario = FormularioReceta(request.POST)
        if formulario.is_valid():
            gestion.editar_receta(receta, formulario.cleaned_data, por=request.user, request=request)
            messages.success(request, f"Se guardaron los cambios de la receta {receta.codigo}.")
            return redirect(RECETAS_LISTA_URL)
    else:
        formulario = FormularioReceta(initial={campo: getattr(receta, campo) for campo in gestion.CAMPOS_EDITABLES})
    return render(request, "recetas/formulario.html", {"formulario": formulario, "receta": receta})


@rol_requerido(*SOLO_ADMINISTRADOR)
@require_POST
def cambiar_estado(request, pk):
    """Habilita o deshabilita. El formulario envía habilitada=1 o habilitada=0 (explícito)."""
    receta = get_object_or_404(Receta, pk=pk)
    habilitar = request.POST.get("habilitada") == "1"
    gestion.cambiar_estado(receta, habilitar, por=request.user, request=request)
    if habilitar:
        messages.success(request, f"La receta {receta.codigo} quedó habilitada.")
    else:
        lotes = receta.lotes.count()
        aviso = f" Los {lotes} lote(s) que ya la usan la conservan." if lotes else ""
        messages.success(
            request, f"La receta {receta.codigo} quedó deshabilitada: no se podrán crear lotes nuevos con ella.{aviso}",
        )
    return redirect(RECETAS_LISTA_URL)
