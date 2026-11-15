"""Fixtures compartidas por varios archivos de prueba."""

import pytest


@pytest.fixture
def catalogos():
    """Vuelve a cargar los catálogos de las migraciones de datos (estados, turnos, roles...).

    Lo usan las pruebas con transaction=True (por ejemplo, las que levantan live_server):
    esas pruebas vacían todas las tablas al terminar, incluidos los catálogos.

    Ejecuta las funciones «cargar_*» de todas las migraciones del proyecto. Todas usan
    get_or_create, así que repetirlas no duplica nada; las que crean triggers se llaman
    «crear_trigger» y quedan fuera. No se usa serialized_rollback porque choca con otras
    pruebas transaccionales de la suite (ver test_alertas_inmutables.py).
    """
    from django.apps import apps
    from django.db.migrations.loader import MigrationLoader
    from django.db.migrations.operations import RunPython

    for migracion in MigrationLoader(None, ignore_no_migrations=True).disk_migrations.values():
        for operacion in migracion.operations:
            if isinstance(operacion, RunPython) and operacion.code.__name__.startswith("cargar"):
                operacion.code(apps, None)
