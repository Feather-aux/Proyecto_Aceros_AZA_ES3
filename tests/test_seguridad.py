"""Configuración de seguridad de la aplicación (ES2 §6.1 y §6.4 · RNF-02 · RNF-03).

Cubre lo que el navegador recibe en cada respuesta: encabezados de seguridad, cookies
protegidas y el paso a HTTPS en producción. La configuración completa de producción
la revisa además `python manage.py check --deploy` en el CI.
"""

import runpy

import pytest
from django.conf import settings
from django.test import override_settings

from usuarios.models import Usuario

LOGIN = "/accounts/login/"
CLAVE = "Zx9qLm2vTb"
SETTINGS = settings.BASE_DIR / "aceros_aza" / "settings.py"


def configuracion(monkeypatch, **variables):
    """Lee settings.py de nuevo, con las variables de entorno indicadas (como lo haría Azure)."""
    for nombre, valor in variables.items():
        monkeypatch.setenv(nombre, valor)
    return runpy.run_path(str(SETTINGS))


@pytest.fixture
def produccion(monkeypatch):
    """Lo que settings.py activa con HTTPS=True. Se lee del archivo real, no se copia aquí."""
    conf = configuracion(monkeypatch, HTTPS="True")
    nombres = ("SECURE_SSL_REDIRECT", "SECURE_HSTS_SECONDS", "SECURE_HSTS_INCLUDE_SUBDOMAINS",
               "SECURE_PROXY_SSL_HEADER")
    with override_settings(**{nombre: conf[nombre] for nombre in nombres}):
        yield


# ---------- Desarrollo y pruebas (sin HTTPS) ----------

@pytest.mark.django_db  # el login consulta la política de acceso (CAPTCHA por IP)
def test_los_encabezados_de_seguridad_estan_en_cada_respuesta(client):
    """Los pone el middleware de Django: si alguien lo quita de settings.py, esta prueba falla."""
    respuesta = client.get(LOGIN)
    assert respuesta["X-Frame-Options"] == "DENY"            # nadie puede mostrar el sitio dentro de un <iframe>
    assert respuesta["X-Content-Type-Options"] == "nosniff"  # el navegador no adivina el tipo de archivo
    assert respuesta["Referrer-Policy"] == "same-origin"     # las URL internas no se envían a otros sitios
    assert respuesta["Cross-Origin-Opener-Policy"] == "same-origin"


@pytest.mark.django_db
def test_la_cookie_de_sesion_no_se_puede_leer_desde_javascript(client):
    Usuario.objects.create_user("ana@aza.cl", CLAVE, nombre_completo="Ana Pérez")
    respuesta = client.post(LOGIN, {"email": "ana@aza.cl", "password": CLAVE})
    cookie = respuesta.cookies["sessionid"]
    assert cookie["httponly"]  # un script inyectado (XSS) no puede robar la sesión
    assert cookie["samesite"] == "Lax"


def test_fuera_de_desarrollo_las_cookies_solo_viajan_por_https(monkeypatch):
    """Con DEBUG=False (Azure) las cookies llevan la marca Secure. Se lee settings.py con DEBUG=False
    porque en tu PC el .env suele tener DEBUG=True, y entonces la cookie de la prueba no la llevaría."""
    conf = configuracion(monkeypatch, DEBUG="False")
    assert conf["SESSION_COOKIE_SECURE"]
    assert conf["CSRF_COOKIE_SECURE"]


@pytest.mark.django_db  # el login consulta la política de acceso (CAPTCHA por IP)
def test_en_desarrollo_no_se_exige_https(client):
    """Sin HTTPS=True (desarrollo y pruebas) no se redirige ni se envía HSTS."""
    respuesta = client.get(LOGIN)
    assert respuesta.status_code == 200
    assert "Strict-Transport-Security" not in respuesta


# ---------- Producción (HTTPS=True en Azure) ----------

def test_en_produccion_http_se_redirige_a_https(client, produccion):
    respuesta = client.get(LOGIN)
    assert respuesta.status_code == 301
    assert respuesta["Location"] == f"https://testserver{LOGIN}"


@pytest.mark.django_db  # el login consulta la política de acceso (CAPTCHA por IP)
def test_detras_del_proxy_de_azure_no_hay_redireccion_sin_fin(client, produccion):
    """Azure recibe el HTTPS y avisa a Django con X-Forwarded-Proto: la página responde normal."""
    respuesta = client.get(LOGIN, headers={"x-forwarded-proto": "https"})
    assert respuesta.status_code == 200
    assert respuesta["Strict-Transport-Security"] == "max-age=3600; includeSubDomains"


def test_en_produccion_los_correos_salen_por_smtp(monkeypatch):
    """CU-02: con EMAIL_HOST definido, el enlace de recuperación se envía de verdad (SMTP con TLS)."""
    correo = configuracion(monkeypatch, EMAIL_HOST="smtp.ejemplo.cl")["MAILERS"]["default"]
    assert correo["BACKEND"] == "django.core.mail.backends.smtp.EmailBackend"
    assert correo["OPTIONS"]["host"] == "smtp.ejemplo.cl"
    assert correo["OPTIONS"]["use_tls"]


def test_la_base_en_la_nube_exige_conexion_cifrada(monkeypatch):
    """ES2: en Azure la base solo acepta conexiones cifradas (TLS); Django también lo exige."""
    base = configuracion(monkeypatch, DB_SSLMODE="require", DB_CONN_MAX_AGE="60")["DATABASES"]["default"]
    assert base["OPTIONS"]["sslmode"] == "require"
    assert base["CONN_MAX_AGE"] == 60
    assert base["CONN_HEALTH_CHECKS"]


def test_en_desarrollo_los_correos_salen_en_la_consola(monkeypatch):
    monkeypatch.delenv("EMAIL_HOST", raising=False)
    correo = configuracion(monkeypatch)["MAILERS"]["default"]
    assert correo["BACKEND"] == "django.core.mail.backends.console.EmailBackend"


def test_el_archivo_elegido_con_archivo_env_manda_sobre_lo_ya_cargado(monkeypatch, tmp_path):
    """La terminal de VS Code ya trae las DB_* del .env; con ARCHIVO_ENV mandan las del archivo elegido."""
    nube = tmp_path / ".env.nube"
    nube.write_text("DB_HOST=aza-pg.postgres.database.azure.com\nDB_SSLMODE=require\n", encoding="utf-8")
    # Lo que la terminal ya trae cargado. Pasarlo por monkeypatch también hace que, al terminar,
    # se restauren los valores originales (load_dotenv escribe directo en os.environ).
    ya_cargado = {"DB_HOST": "localhost", "DB_SSLMODE": "prefer"}
    base = configuracion(monkeypatch, **ya_cargado, ARCHIVO_ENV=str(nube))["DATABASES"]["default"]
    assert base["HOST"] == "aza-pg.postgres.database.azure.com"
    assert base["OPTIONS"]["sslmode"] == "require"
