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

CLASE_ESTADO = {APROBADO: "success", RECHAZADO: "danger", SIN_RECETA: "secondary"}
SIN_OPERADOR = "Sin operador asignado"


def resumen(inspeccion, alerta=None):
    """Datos de una inspección para pantalla. Si no se pasa `alerta`, se usa la de la inspección."""
    if alerta is None:
        alerta = getattr(inspeccion, "alerta", None)  # None si no generó alerta
    capturada = timezone.localtime(inspeccion.capturada_en)
    tiene_limites = (
        inspeccion.limite_min_aplicado is not None and inspeccion.limite_max_aplicado is not None
    )
    estado = inspeccion.estado.nombre  # el estado es un registro del catálogo (FK)
    datos = {
        "id": inspeccion.pk,
        "angulo": formato_grados(inspeccion.angulo_grados),
        "estado": estado,
        "estado_texto": estado,
        "clase_estado": CLASE_ESTADO.get(estado, "secondary"),
        "fecha": capturada.strftime("%d-%m-%Y"),
        "hora": capturada.strftime("%H:%M:%S"),
        "batch": inspeccion.batch.codigo_externo,
        "codigo_batch": inspeccion.batch.codigo,  # Robotic Systems: «código que habla»
        "lote": inspeccion.batch.lote.codigo,
        "receta": inspeccion.receta.codigo if inspeccion.receta else "Sin receta asociada",
        "limites": (
            f"{formato_grados(inspeccion.limite_min_aplicado)} – "
            f"{formato_grados(inspeccion.limite_max_aplicado)}"
            if tiene_limites
            else "—"
        ),
        "umbral": formato_grados(inspeccion.umbral_aplicado) if inspeccion.umbral_aplicado is not None else "—",
        # SC-01: operador a cargo del lote al capturarse (copia guardada en la ingesta).
        "operador": inspeccion.operador.nombre_completo if inspeccion.operador_id else SIN_OPERADOR,
        "alerta": None,
    }
    if alerta is not None:
        critica = alerta.severidad.nombre == CRITICA
        datos["alerta"] = {
            "severidad": alerta.severidad.nombre,
            "titulo": "Alerta crítica" if critica else "Alerta cercana al límite",
            "clase": "danger" if critica else "warning",
            "mensaje": alerta.mensaje,
        }
    return datos
