"""Ayudas de fechas compartidas por los módulos.

Los filtros «desde / hasta» de las pantallas reciben días (DateField), pero las columnas
guardan fecha y hora (DateTimeField, en UTC). Comparar con `campo__date` obliga a PostgreSQL
a convertir CADA fila a fecha, y entonces no puede usar el índice de la columna (RNF-05).
Aquí el día se convierte en un rango de instantes, que sí usa el índice.
"""

from datetime import datetime, time, timedelta

from django.utils import timezone


def inicio_del_dia(fecha):
    """Primer instante de `fecha` en la hora local del proyecto (TIME_ZONE, Santiago)."""
    return timezone.make_aware(datetime.combine(fecha, time.min))


def filtro_por_dias(campo, desde=None, hasta=None):
    """Condiciones para filtrar un DateTimeField por días completos, ambos inclusive.

    Devuelve un diccionario para usar con `.filter(**...)`. Por ejemplo, del 10 al 12:
    campo >= 10 a las 00:00  y  campo < 13 a las 00:00 (así el día 12 entra completo).
    """
    condiciones = {}
    if desde:
        condiciones[f"{campo}__gte"] = inicio_del_dia(desde)
    if hasta:
        condiciones[f"{campo}__lt"] = inicio_del_dia(hasta + timedelta(days=1))
    return condiciones
