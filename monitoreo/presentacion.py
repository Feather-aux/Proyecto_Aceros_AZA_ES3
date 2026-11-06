"""Convierte una inspección en un diccionario listo para mostrar (HTML y JSON).

Colores de estado según RF-13: Aprobado verde, Rechazado rojo, Sin Receta gris,
alerta cercana amarilla. CAMPOS DE INSPECCION: ver selectores.py.
"""

from django.utils import timezone

from alertas.reglas import (
    APROBADO,
    CRITICA,
    RECHAZADO,
    SIN_RECETA,
    formato_grados,
)

TEXTO_ESTADO = {APROBADO: "Aprobado", RECHAZADO: "Rechazado", SIN_RECETA: "Sin Receta"}
CLASE_ESTADO = {APROBADO: "success", RECHAZADO: "danger", SIN_RECETA: "secondary"}


def resumen(inspeccion, alerta=None):
    """Datos de una inspección para pantalla. Si no se pasa `alerta`, se usa la de la inspección."""
    if alerta is None:
        alerta = getattr(inspeccion, "alerta", None)  # None si no generó alerta
    capturada = timezone.localtime(inspeccion.capturada_en)
    tiene_limites = (
        inspeccion.limite_min_aplicado is not None and inspeccion.limite_max_aplicado is not None
    )
    datos = {
        "id": inspeccion.pk,
        "angulo": formato_grados(inspeccion.angulo),
        "estado": inspeccion.estado,
        "estado_texto": TEXTO_ESTADO.get(inspeccion.estado, inspeccion.estado),
        "clase_estado": CLASE_ESTADO.get(inspeccion.estado, "secondary"),
        "fecha": capturada.strftime("%d-%m-%Y"),
        "hora": capturada.strftime("%H:%M:%S"),
        "batch": inspeccion.batch.codigo_externo,
        "lote": inspeccion.batch.lote.codigo,
        "receta": inspeccion.receta.codigo if inspeccion.receta else "Sin receta asociada",
        "limites": (
            f"{formato_grados(inspeccion.limite_min_aplicado)} – "
            f"{formato_grados(inspeccion.limite_max_aplicado)}"
            if tiene_limites
            else "—"
        ),
        "umbral": formato_grados(inspeccion.umbral_aplicado) if inspeccion.umbral_aplicado is not None else "—",
        "alerta": None,
    }
    if alerta is not None:
        critica = alerta.severidad == CRITICA
        datos["alerta"] = {
            "severidad": alerta.severidad,
            "titulo": "Alerta crítica" if critica else "Alerta cercana al límite",
            "clase": "danger" if critica else "warning",
            "mensaje": alerta.mensaje,
        }
    return datos
