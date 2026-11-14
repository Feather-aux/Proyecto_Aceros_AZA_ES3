"""Consulta de la bitácora de auditoría (RF-20, CU-15). Solo Administrador.

No hay vistas para modificar ni borrar eventos: no existen (RN-08, CP-21).
"""

from django.core.paginator import Paginator
from django.shortcuts import render
from django.views.decorators.http import require_GET

from usuarios.permisos import SOLO_ADMINISTRADOR, rol_requerido

from .forms import FiltroAuditoria
from .models import EventoAuditoria

EVENTOS_POR_PAGINA = 25


def detalle_de_cambios(evento):
    """Lista de (campo, valor previo, valor nuevo) para mostrar en la tabla."""
    previo, nuevo = evento.valor_previo or {}, evento.valor_nuevo or {}
    campos = list(dict.fromkeys([*previo, *nuevo]))  # une las llaves sin repetir y sin perder el orden
    return [(campo, previo.get(campo), nuevo.get(campo)) for campo in campos]


@rol_requerido(*SOLO_ADMINISTRADOR)  # primero quién puede entrar...
@require_GET                         # ...y después cómo: solo lectura, nunca POST
def lista(request):
    filtro = FiltroAuditoria(request.GET or None)
    eventos = EventoAuditoria.objects.select_related("usuario", "accion")
    if filtro.is_valid():
        eventos = filtro.filtrar(eventos)

    pagina = Paginator(eventos, EVENTOS_POR_PAGINA).get_page(request.GET.get("pagina"))
    filas = [(evento, detalle_de_cambios(evento)) for evento in pagina]
    return render(request, "auditoria/lista.html", {"filtro": filtro, "pagina": pagina, "filas": filas})
