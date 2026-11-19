"""Fixtures y hooks compartidos por varios archivos de prueba."""

import os
import threading

import pytest

# Hilos que abre el servidor de live_server para atender cada petición (socketserver.ThreadingMixIn).
HILO_DE_PETICION = "(process_request_thread)"
ESPERA_HILOS_S = 30


def pytest_configure(config):
    """Las pruebas usan siempre la base local: nunca la que eligió ARCHIVO_ENV (por ejemplo, la de Azure).

    En una ventana con ARCHIVO_ENV, pytest crearía su base de prueba en ese servidor (lento, por internet)
    y, como el archivo elegido manda sobre las variables, las pruebas que simulan otra configuración
    (DEBUG=False, HTTPS=True) leerían los valores del archivo en vez de los suyos.
    """
    if "ARCHIVO_ENV" in os.environ:
        pytest.exit(f"Esta ventana tiene ARCHIVO_ENV={os.environ['ARCHIVO_ENV']}: corre las pruebas en otra "
                    "ventana, o primero ejecuta  Remove-Item Env:ARCHIVO_ENV", returncode=4)


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_teardown(item):
    """Antes de desmontar una prueba con live_server, espera a que el servidor termine sus peticiones.

    live_server atiende cada petición en un hilo daemon. Si ese hilo sigue vivo cuando la prueba termina
    (runner lento o cliente que agotó su espera), choca con la base ya bloqueada por pytest-django
    («Database access not allowed»), escribe el error en stderr y, si eso coincide con el cierre de Python,
    el intérprete aborta (Fatal Python error: _enter_buffered_busy, código 134) aunque todo haya pasado.
    Este hook corre antes que cualquier finalizador de fixtures, con la base todavía habilitada.
    """
    if "live_server" not in getattr(item, "fixturenames", ()):
        return
    actual = threading.current_thread()
    for hilo in threading.enumerate():
        if hilo is not actual and HILO_DE_PETICION in hilo.name:
            hilo.join(ESPERA_HILOS_S)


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
