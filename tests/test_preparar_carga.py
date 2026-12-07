"""Comando preparar_carga (pruebas de carga con Locust · observación 4 del docente)."""

import pytest
from django.core.management import CommandError, call_command

from inspecciones.models import TokenIngesta
from produccion.models import Lote
from usuarios.models import Usuario

pytestmark = pytest.mark.django_db

CLAVE = "Clave-Carga-Prueba-2026"


def test_sin_clave_no_crea_nada(monkeypatch):
    monkeypatch.delenv("CARGA_CLAVE", raising=False)
    with pytest.raises(CommandError, match="CARGA_CLAVE"):
        call_command("preparar_carga")
    assert not Lote.objects.filter(codigo__startswith="CARGA-").exists()


def test_crea_lotes_cuentas_y_token_y_muestra_las_variables(monkeypatch, capsys):
    monkeypatch.setenv("CARGA_CLAVE", CLAVE)
    call_command("preparar_carga")
    salida = capsys.readouterr().out

    assert set(Lote.objects.values_list("codigo", flat=True)) == {"CARGA-CAMARAS", "CARGA-VIGIA"}
    operador = Usuario.objects.get(email="carga-operador@aceros-aza.local")
    assert operador.check_password(CLAVE) and not operador.debe_cambiar_contrasena
    assert TokenIngesta.objects.count() == 1
    assert '$env:CARGA_TOKEN = "' in salida
    assert CLAVE not in salida                      # la clave no se repite en pantalla


def test_se_puede_ejecutar_de_nuevo_sin_duplicar(monkeypatch):
    monkeypatch.setenv("CARGA_CLAVE", CLAVE)
    call_command("preparar_carga")
    call_command("preparar_carga")
    assert Lote.objects.filter(codigo__startswith="CARGA-").count() == 2
    assert Usuario.objects.filter(email__startswith="carga-").count() == 2
    assert TokenIngesta.objects.count() == 2        # un token nuevo por preparación
