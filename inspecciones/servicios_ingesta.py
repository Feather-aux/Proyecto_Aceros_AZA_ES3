"""Reglas de la ingesta de inspecciones (módulo 6 del Plan ES3, Tomás).

Cubre en este paso: RF-08 · RN-04 · CU-13 (cálculo del estado) · base de CP-09 y CP-11.

Más adelante este archivo tendrá la función que registra una inspección recibida
por la API (validación, duplicados, copia de límites y llamada a las alertas).
"""

from .models import EstadoInspeccion


def calcular_estado(angulo, limite_min=None, limite_max=None):
    """Devuelve el nombre del estado de una inspección según los límites de su receta.

    Es una función pura: no consulta la base de datos ni depende de la hora,
    así que se prueba sin servidor ni base de datos.

    - Sin límites (no hay receta habilitada)  -> Sin receta (RN-04).
    - limite_min <= angulo <= limite_max      -> Aprobado (los bordes cuentan como dentro).
    - Fuera de ese rango                       -> Rechazado.

    Los valores deben llegar como Decimal (no float), igual que en la base de datos,
    para que 170.00 sea exactamente 170.00 y no 169.99999.
    """
    if limite_min is None or limite_max is None:
        return EstadoInspeccion.SIN_RECETA
    if limite_min <= angulo <= limite_max:
        return EstadoInspeccion.APROBADO
    return EstadoInspeccion.RECHAZADO
