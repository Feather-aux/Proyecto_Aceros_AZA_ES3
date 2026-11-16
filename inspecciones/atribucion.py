"""Atribución de inspecciones al operador a cargo del lote (SC-01 · RF-22 · RN-10).

La ingesta atribuye cada inspección al recibirla (servicios_ingesta.registrar_inspeccion). Este
archivo cubre la única excepción: un turno registrado después (RF-27) completa las inspecciones
que quedaron SIN operador en su horario. Nunca reemplaza una atribución ya hecha.
"""

from .models import Inspeccion


def atribuir_inspecciones_sin_operador(asignacion):
    """Atribuye al turno las inspecciones de su lote y horario que no tenían operador. Devuelve cuántas."""
    return (
        Inspeccion.objects.filter(
            batch__lote_id=asignacion.lote_id,
            operador__isnull=True,
            capturada_en__gte=asignacion.inicio,
            capturada_en__lt=asignacion.fin,
        )
        .update(asignacion=asignacion, operador_id=asignacion.operador_id)
    )
