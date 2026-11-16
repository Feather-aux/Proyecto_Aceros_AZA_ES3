"""Errores de negocio del módulo de producción (los comparten gestion.py y asignaciones.py)."""


class OperacionNoPermitida(Exception):
    """Una regla de negocio impide la operación. El mensaje se muestra a la persona."""
