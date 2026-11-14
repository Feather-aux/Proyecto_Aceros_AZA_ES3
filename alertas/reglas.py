"""Reglas de negocio de las alertas (RF-12, RF-13, RF-19).

Son funciones puras: no consultan la base de datos, así se prueban solas y
valen igual desde la API de ingesta que desde cualquier pantalla.
Recibe el estado como texto (el nombre del estado), igual que calcular_estado().
"""

from decimal import Decimal, InvalidOperation

from inspecciones.models import EstadoInspeccion

from .models import SeveridadAlerta

# Estados oficiales de una inspección: los define el catálogo de inspecciones
# ("Aprobado", "Rechazado", "Sin receta"). Aquí solo se reutilizan sus constantes.
APROBADO = EstadoInspeccion.APROBADO
RECHAZADO = EstadoInspeccion.RECHAZADO
SIN_RECETA = EstadoInspeccion.SIN_RECETA

# Severidades de una alerta (CP-10 y CP-12): las del catálogo severidad_alerta.
CRITICA = SeveridadAlerta.CRITICA
ADVERTENCIA = SeveridadAlerta.ADVERTENCIA

# Umbral preventivo, en grados. SUPUESTO ACADÉMICO por validar con la contraparte.
UMBRAL_POR_DEFECTO = Decimal("2.00")
UMBRAL_MINIMO = Decimal("0.00")  # 0 desactiva las alertas preventivas
UMBRAL_MAXIMO = Decimal("10.00")


def _dec(valor):
    """Convierte a Decimal sin arrastrar errores de float (None se conserva)."""
    return None if valor is None else Decimal(str(valor))


def formato_grados(valor):
    """183.4 -> '183,40°' (coma decimal, como se muestra en pantalla)."""
    return f"{_dec(valor):.2f}".replace(".", ",") + "°"


def severidad_alerta(estado, angulo, limite_min, limite_max, umbral):
    """Decide si una inspección genera alerta y de qué severidad.

    - RECHAZADO                              -> CRITICA.
    - APROBADO a <= umbral grados de un límite -> ADVERTENCIA (alerta cercana).
    - SIN_RECETA o aprobado lejos del límite   -> None (no hay alerta).
    """
    if estado == RECHAZADO:
        return CRITICA
    if estado != APROBADO:
        return None
    if limite_min is None or limite_max is None or umbral is None:
        return None
    umbral = _dec(umbral)
    if umbral <= 0:
        return None
    angulo = _dec(angulo)
    distancia = min(angulo - _dec(limite_min), _dec(limite_max) - angulo)
    return ADVERTENCIA if distancia <= umbral else None


def mensaje_alerta(severidad, angulo, limite_min, limite_max):
    """Texto corto para mostrar al operador."""
    rango = f"{formato_grados(limite_min)} – {formato_grados(limite_max)}"
    if severidad == CRITICA:
        return f"Rechazado: {formato_grados(angulo)} está fuera del rango {rango}."
    return f"Cercano al límite: {formato_grados(angulo)} dentro del rango {rango}."


def validar_umbral(valor):
    """Convierte y valida el umbral configurado. Lanza ValueError si no sirve."""
    try:
        umbral = Decimal(str(valor).strip().replace(",", "."))
    except InvalidOperation:
        raise ValueError("El umbral debe ser un número.") from None
    if not umbral.is_finite():
        raise ValueError("El umbral debe ser un número.")
    if not (UMBRAL_MINIMO <= umbral <= UMBRAL_MAXIMO):
        raise ValueError(
            f"El umbral debe estar entre {int(UMBRAL_MINIMO)} y {int(UMBRAL_MAXIMO)} grados."
        )
    return umbral.quantize(Decimal("0.01"))
