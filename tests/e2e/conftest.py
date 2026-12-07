"""Pruebas de punta a punta (E2E) con Playwright: un navegador real contra el servidor real (live_server).

Observación 5 del docente (ES3). Recorren la interfaz como lo haría cada perfil: acceso, administración,
monitoreo, trazabilidad y gestión. No corren con `pytest -q` (pytest.ini las excluye); se ejecutan con:

    pip install -r requirements-e2e.txt
    python -m playwright install chromium
    python -m pytest -m e2e tests/e2e

El CI las corre en un trabajo propio («e2e»).
"""

import os
from decimal import Decimal

import pytest

# Playwright (síncrono) mantiene un bucle asyncio abierto en el hilo de la prueba; Django lo detecta y
# bloquea el acceso a la base. En las pruebas es seguro: cada consulta sigue siendo síncrona.
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "true")

CLAVE = "Zx9qLm2vTb"

try:  # sin requirements-e2e.txt (por ejemplo, en el trabajo «calidad» del CI) estas pruebas ni se cargan
    import playwright  # noqa: F401
except ImportError:
    collect_ignore_glob = ["test_*.py"]


def pytest_collection_modifyitems(items):
    """Todo lo que está en tests/e2e lleva la marca «e2e»."""
    for item in items:
        if "/e2e/" in str(item.fspath).replace("\\", "/"):
            item.add_marker(pytest.mark.e2e)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_call(item):
    """Al terminar cada prueba se cierra el navegador de esa prueba.

    El navegador deja conexiones abiertas (keep-alive) y cada una ocupa un hilo de live_server. Sin cerrarlo,
    tests/conftest.py esperaría a esos hilos hasta su límite antes de desmontar la base de datos.
    """
    yield
    pagina = item.funcargs.get("page")
    if pagina is not None:
        pagina.context.close()


@pytest.fixture(scope="session")
def browser_type_launch_args(browser_type_launch_args):
    """PLAYWRIGHT_CHROMIUM permite usar un Chromium ya instalado (sin descargarlo)."""
    ruta = os.environ.get("PLAYWRIGHT_CHROMIUM")
    return {**browser_type_launch_args, **({"executable_path": ruta} if ruta else {})}


@pytest.fixture
def planta(transactional_db, catalogos):
    """Una persona por rol, la receta R-06 (170–190°), el lote abierto L-001 y un token de ingesta."""
    from django.utils import timezone

    from inspecciones.servicios_tokens import crear_token
    from produccion.models import Lote
    from recetas.models import Receta
    from usuarios.models import Rol, Usuario

    def persona(rol, email, nombre):
        return Usuario.objects.create_user(email, CLAVE, nombre_completo=nombre, rol=Rol.objects.get(nombre=rol))

    receta = Receta.objects.create(codigo="R-06", espesor_mm=Decimal("6.00"), materialidad="SAE 1008",
                                   limite_min=Decimal("170"), limite_max=Decimal("190"))
    return {
        "operador": persona(Rol.OPERADOR, "ana@aza.cl", "Ana Pérez"),
        "supervisor": persona(Rol.SUPERVISOR, "sofia@aza.cl", "Sofía Rojas"),
        "admin": persona(Rol.ADMINISTRADOR, "gustavo@aza.cl", "Gustavo Quezada"),
        "receta": receta,
        "lote": Lote.objects.create(codigo="L-001", receta=receta, fecha_inicio=timezone.now()),
        "token": crear_token("Pruebas E2E")[1],  # (registro, token real)
    }


def entrar(page, live_server, email, clave=CLAVE):
    """Inicia sesión desde la pantalla de login, como una persona."""
    page.goto(f"{live_server.url}/accounts/login/")
    page.get_by_label("Correo institucional").fill(email)
    page.get_by_label("Contraseña").fill(clave)
    page.get_by_role("button", name="Ingresar").click()


def confirmar(page):
    """Acepta el diálogo de confirmación propio (static/js/confirmar.js)."""
    page.locator("#dialogo-confirmacion-aceptar").click()
