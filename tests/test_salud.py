"""Ruta de salud /salud/ para el Health check de Azure App Service (Hoja de ruta M0 · RNF-11).

Azure da por sana una instancia solo si /salud/ responde entre 200 y 299, sin seguir redirecciones.
"""

import runpy

import pytest
from django.conf import settings
from django.db import OperationalError
from django.test import override_settings

import aceros_aza.salud

SALUD = "/salud/"

pytestmark = pytest.mark.django_db


class BaseCaida:
    """Reemplaza la conexión a PostgreSQL: cualquier consulta falla, como si el servidor no respondiera."""

    def cursor(self):
        raise OperationalError("could not connect to server: Connection refused (host interno 10.0.0.4)")


def test_con_la_base_de_datos_arriba_responde_200(client):
    respuesta = client.get(SALUD)
    assert respuesta.status_code == 200
    assert respuesta.json() == {"estado": "ok", "base_de_datos": "ok"}


def test_sin_base_de_datos_responde_503_sin_detalles_internos(client, monkeypatch):
    """Azure saca de servicio la instancia; el motivo va al log, no a la respuesta (ES2 §6.4)."""
    monkeypatch.setattr(aceros_aza.salud, "connection", BaseCaida())
    respuesta = client.get(SALUD)
    assert respuesta.status_code == 503
    assert respuesta.json() == {"estado": "error", "base_de_datos": "sin conexión"}
    assert "10.0.0.4" not in respuesta.content.decode()


def test_no_pide_sesion_ni_se_guarda_en_cache(client):
    respuesta = client.get(SALUD)
    assert respuesta.status_code == 200  # sin sesión: no redirige al acceso
    assert "no-cache" in respuesta["Cache-Control"]


def test_solo_acepta_consultas(client):
    assert client.head(SALUD).status_code == 200
    assert client.post(SALUD).status_code == 405


def test_en_produccion_no_se_redirige_a_https(client, monkeypatch):
    """Con HTTPS=True todo http:// se redirige, salvo /salud/: Azure contaría el 301 como falla."""
    monkeypatch.setenv("HTTPS", "True")
    conf = runpy.run_path(str(settings.BASE_DIR / "aceros_aza" / "settings.py"))
    with override_settings(SECURE_SSL_REDIRECT=conf["SECURE_SSL_REDIRECT"],
                           SECURE_REDIRECT_EXEMPT=conf["SECURE_REDIRECT_EXEMPT"]):
        assert client.get(SALUD).status_code == 200
        assert client.get("/accounts/login/").status_code == 301  # el resto sí se redirige
