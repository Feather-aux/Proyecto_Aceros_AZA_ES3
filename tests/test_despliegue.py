"""Configuración para Azure App Service (módulo final M12 · observación 3 del docente).

Se lee settings.py de nuevo con las variables que define Azure, igual que en test_seguridad.py.
"""

from django.conf import settings

from tests.test_seguridad import configuracion

RAIZ = settings.BASE_DIR


def test_el_nombre_del_sitio_en_azure_se_acepta_solo(monkeypatch):
    conf = configuracion(monkeypatch, WEBSITE_HOSTNAME="aceros-aza.azurewebsites.net")
    assert "aceros-aza.azurewebsites.net" in conf["ALLOWED_HOSTS"]
    assert "https://aceros-aza.azurewebsites.net" in conf["CSRF_TRUSTED_ORIGINS"]


def test_fuera_de_azure_no_se_agrega_ningun_sitio(monkeypatch):
    monkeypatch.delenv("WEBSITE_HOSTNAME", raising=False)
    monkeypatch.delenv("CSRF_TRUSTED_ORIGINS", raising=False)
    assert configuracion(monkeypatch)["CSRF_TRUSTED_ORIGINS"] == []


def test_whitenoise_entrega_los_estaticos_justo_despues_de_la_seguridad():
    assert settings.MIDDLEWARE[:2] == ["django.middleware.security.SecurityMiddleware",
                                       "whitenoise.middleware.WhiteNoiseMiddleware"]
    assert settings.STATIC_ROOT == RAIZ / "staticfiles"


def test_el_arranque_migra_y_usa_gunicorn_con_finales_de_linea_de_linux():
    script = (RAIZ / "startup.sh").read_bytes()
    assert b"\r\n" not in script                       # un CRLF de Windows rompería bash en Azure
    texto = script.decode()
    assert "manage.py migrate --noinput" in texto
    assert "exec gunicorn aceros_aza.wsgi" in texto
    assert "*.sh text eol=lf" in (RAIZ / ".gitattributes").read_text()


def test_produccion_instala_solo_lo_necesario():
    produccion = (RAIZ / "requirements.txt").read_text().lower()
    for paquete in ("django==", "gunicorn==", "whitenoise==", "psycopg=="):
        assert paquete in produccion
    for herramienta in ("pytest", "ruff", "bandit", "pip-audit", "playwright", "locust"):
        assert herramienta not in produccion
