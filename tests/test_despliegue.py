"""Configuración para Azure (módulo final M12 · observación 3 del docente): App Service y Container Apps.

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
    for nombre in ("WEBSITE_HOSTNAME", "CONTAINER_APP_NAME", "CONTAINER_APP_ENV_DNS_SUFFIX",
                   "CSRF_TRUSTED_ORIGINS", "IP_DESDE_PROXY"):
        monkeypatch.delenv(nombre, raising=False)
    conf = configuracion(monkeypatch)
    assert conf["CSRF_TRUSTED_ORIGINS"] == []
    assert conf["IP_DESDE_PROXY"] is False   # sin proxy delante, X-Forwarded-For lo podría inventar cualquiera


# ---------- Azure Container Apps (App Service tiene cuota 0 en Azure for Students) ----------

SUFIJO_ACA = "gentlesky-1a2b3c4d.canadacentral.azurecontainerapps.io"


def test_en_container_apps_el_nombre_del_sitio_se_arma_y_se_acepta_solo(monkeypatch):
    monkeypatch.delenv("WEBSITE_HOSTNAME", raising=False)
    monkeypatch.delenv("IP_DESDE_PROXY", raising=False)
    conf = configuracion(monkeypatch, CONTAINER_APP_NAME="aceros-aza", CONTAINER_APP_ENV_DNS_SUFFIX=SUFIJO_ACA)
    sitio = f"aceros-aza.{SUFIJO_ACA}"
    assert conf["SITIO_AZURE"] == sitio
    assert sitio in conf["ALLOWED_HOSTS"]
    assert f"https://{sitio}" in conf["CSRF_TRUSTED_ORIGINS"]
    assert conf["IP_DESDE_PROXY"] is True    # la IP real llega en X-Forwarded-For desde el balanceador


def test_con_solo_una_de_las_dos_variables_no_se_inventa_un_sitio(monkeypatch):
    monkeypatch.delenv("WEBSITE_HOSTNAME", raising=False)
    monkeypatch.delenv("CONTAINER_APP_ENV_DNS_SUFFIX", raising=False)
    monkeypatch.delenv("CSRF_TRUSTED_ORIGINS", raising=False)
    conf = configuracion(monkeypatch, CONTAINER_APP_NAME="aceros-aza")
    assert conf["SITIO_AZURE"] == ""
    assert conf["CSRF_TRUSTED_ORIGINS"] == []


def test_la_imagen_no_corre_como_root_y_arranca_con_startup():
    dockerfile = (RAIZ / "Dockerfile").read_text()
    assert dockerfile.startswith("#") and "FROM python:3.13-slim" in dockerfile
    assert "pip install -r requirements.txt" in dockerfile       # solo producción, no requirements-dev
    assert "collectstatic --noinput" in dockerfile               # estáticos dentro de la imagen
    assert "\nUSER aza\n" in dockerfile                          # usuario sin privilegios
    assert 'CMD ["bash", "startup.sh"]' in dockerfile            # migra y arranca Gunicorn
    # Sin esta etiqueta, el GITHUB_TOKEN del workflow no puede crear el paquete en ghcr.io («denied»).
    assert 'org.opencontainers.image.source="https://github.com/Feather-aux/Proyecto_Aceros_AZA_ES3"' in dockerfile


def test_la_imagen_no_lleva_secretos_ni_pruebas():
    excluido = (RAIZ / ".dockerignore").read_text().splitlines()
    for ruta in (".env", ".env.*", ".git", "tests", "docs", "carga", "requirements-dev.txt"):
        assert ruta in excluido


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


# ---------- SITIO_AZURE: la dirección real, entregada por el workflow (10-12-2026) ----------

def test_sitio_azure_explicito_tiene_prioridad_y_activa_el_proxy(monkeypatch):
    """El entorno «Rápido» de Container Apps no definió las variables y /salud/ respondía 400 (DisallowedHost)."""
    for nombre in ("WEBSITE_HOSTNAME", "CONTAINER_APP_NAME", "CONTAINER_APP_ENV_DNS_SUFFIX", "IP_DESDE_PROXY",
                   "CSRF_TRUSTED_ORIGINS"):
        monkeypatch.delenv(nombre, raising=False)
    sitio = "aceros-aza.happyglacier-710db161.canadacentral.azurecontainerapps.io"
    conf = configuracion(monkeypatch, SITIO_AZURE=f" {sitio} ")
    assert conf["SITIO_AZURE"] == sitio
    assert sitio in conf["ALLOWED_HOSTS"]
    assert f"https://{sitio}" in conf["CSRF_TRUSTED_ORIGINS"]
    # Sin esto, todos tendrían la IP del balanceador y el freno por IP los bloquearía juntos.
    assert conf["IP_DESDE_PROXY"] is True


def test_sitio_azure_gana_a_las_variables_de_container_apps(monkeypatch):
    monkeypatch.delenv("WEBSITE_HOSTNAME", raising=False)
    conf = configuracion(monkeypatch, SITIO_AZURE="real.example.io", CONTAINER_APP_NAME="otra",
                         CONTAINER_APP_ENV_DNS_SUFFIX="sufijo.io")
    assert conf["SITIO_AZURE"] == "real.example.io"


def test_el_workflow_pide_la_direccion_antes_de_publicar_y_se_la_entrega_a_django():
    flujo = (RAIZ / ".github" / "workflows" / "despliegue.yml").read_text()
    pedir = flujo.index("--query properties.configuration.ingress.fqdn")
    publicar = flujo.index("az containerapp update")
    assert pedir < publicar
    assert 'SITIO_AZURE="$sitio"' in flujo
