"""Vistas del módulo de alertas: lista, visualización y umbral configurable.

Cubre CU-04 y CU-12 · RF-12, RF-13, RF-19 · RN-07.
"""

from django.contrib import messages
from django.core.paginator import Paginator
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from monitoreo.presentacion import resumen
from monitoreo.selectores import alertas_con_contexto
from monitoreo.turnos import turno_actual

from .forms import FormularioUmbral
from .models import SeveridadAlerta
from usuarios.permisos import SUPERVISION, TODOS, es_operador, rol_requerido
from .reglas import formato_grados
from .servicios import AlertaService
from .utiles import destino_seguro

POR_PAGINA = 25


def _rango(usuario):
    if es_operador(usuario):
        _, inicio, fin = turno_actual()
        return (inicio, fin)
    return None


@rol_requerido(*TODOS)
def lista(request):
    """CU-04: alertas pendientes (por defecto), visualizadas o todas."""
    estado = request.GET.get("estado", "pendientes")
    severidad = request.GET.get("severidad", "")
    consulta = alertas_con_contexto(_rango(request.user))
    if estado == "pendientes":
        consulta = consulta.filter(visualizada_en__isnull=True)
    elif estado == "visualizadas":
        consulta = consulta.filter(visualizada_en__isnull=False)
    if severidad in (SeveridadAlerta.CRITICA, SeveridadAlerta.ADVERTENCIA):
        consulta = consulta.filter(severidad__nombre=severidad)

    pagina = Paginator(consulta, POR_PAGINA).get_page(request.GET.get("pagina"))
    filas = [{"alerta": a, "i": resumen(a.inspeccion, a)} for a in pagina.object_list]
    sin_pagina = request.GET.copy()
    sin_pagina.pop("pagina", None)
    return render(request, "alertas/lista.html", {
        "filas": filas,
        "pagina": pagina,
        "total": pagina.paginator.count,
        "estado": estado,
        "severidad": severidad,
        "operador": es_operador(request.user),
        "qs": sin_pagina.urlencode(),
        "volver": request.get_full_path(),
    })


@rol_requerido(*TODOS)
@require_POST
def visualizar(request, pk):
    """Marca una alerta como visualizada (queda registrado quién y cuándo)."""
    alerta = alertas_con_contexto(_rango(request.user)).filter(pk=pk).first()
    if alerta is None:
        raise Http404
    AlertaService.visualizar(alerta, request.user)
    messages.success(request, "Alerta marcada como visualizada.")
    return redirect(destino_seguro(request, reverse("alertas:lista")))


@rol_requerido(*SUPERVISION)
def umbral(request):
    """CU-12: configurar el umbral de alerta preventiva."""
    actual = AlertaService.obtener_umbral()
    if request.method == "POST":
        formulario = FormularioUmbral(request.POST)
        if formulario.is_valid():
            nuevo = AlertaService.actualizar_umbral(formulario.cleaned_data["umbral"], request.user)
            messages.success(
                request,
                f"Umbral actualizado a {formato_grados(nuevo)}. Se aplicará a las próximas inspecciones.",
            )
            return redirect("alertas:umbral")
    else:
        formulario = FormularioUmbral(initial={"umbral": actual})
    return render(request, "alertas/umbral.html", {
        "formulario": formulario,
        "actual": formato_grados(actual),
        "cambio": AlertaService.ultimo_cambio_umbral(),
    })
