"""Las páginas con sesión iniciada comparten el marco layout/app.html.

Así todas tienen los mismos márgenes, el menú y los mensajes en el mismo lugar,
sin repetir ese HTML en cada plantilla.
"""

import re

import pytest

from produccion.models import Lote
from recetas.models import Receta
from usuarios.models import Rol, Usuario

pytestmark = pytest.mark.django_db


@pytest.fixture
def cliente_admin(client):
    admin = Usuario.objects.create_user("admin@aza.cl", None, nombre_completo="Admin Prueba",
                                        rol=Rol.objects.get(nombre=Rol.ADMINISTRADOR))
    client.force_login(admin)
    return client


def paginas():
    receta = Receta.objects.create(codigo="R-06", espesor_mm=6, materialidad="SAE 1008",
                                   limite_min=170, limite_max=190)
    lote = Lote.objects.create(codigo="L-001", receta=receta)
    return ["/", "/usuarios/", "/usuarios/nuevo/", "/recetas/", "/recetas/nueva/",
            f"/recetas/{receta.pk}/editar/", "/lotes/", "/lotes/nuevo/", f"/lotes/{lote.pk}/",
            "/auditoria/", "/monitoreo/", "/alertas/"]


def test_las_paginas_con_sesion_usan_el_marco_comun(cliente_admin):
    for url in paginas():
        respuesta = cliente_admin.get(url)
        assert respuesta.status_code == 200, url
        usadas = [plantilla.name for plantilla in respuesta.templates]
        assert "layout/app.html" in usadas, url
        assert respuesta.content.decode().count("<main") == 1, url


def test_el_mensaje_aparece_una_sola_vez(cliente_admin):
    """Antes cada lista tenía su propio bloque de mensajes; ahora lo pone solo el marco."""
    respuesta = cliente_admin.post("/recetas/nueva/", {
        "codigo": "R-08", "espesor_mm": "8", "materialidad": "SAE 1010",
        "limite_min": "160", "limite_max": "185", "angulo_ideal": "172.5", "rendimiento_km": "6",
        "habilitada": "on",
    }, follow=True)
    texto = respuesta.content.decode()
    assert texto.count("Receta R-08 creada.") == 1
    assert texto.index("Receta R-08 creada.") < texto.index("<h1")  # arriba del título, como en monitoreo


# ---------- Detalles de la interfaz del prototipo ES2 ----------

def test_la_barra_superior_lleva_a_cambiar_mi_contrasena(cliente_admin):
    """Cualquiera puede cambiar su contraseña cuando quiera, no solo cuando se le obliga (SC-01)."""
    assert 'href="/accounts/cambiar-contrasena/"' in cliente_admin.get("/").content.decode()


def test_las_migas_nombran_la_pagina_de_cambio_de_contrasena(cliente_admin):
    texto = cliente_admin.get("/accounts/cambiar-contrasena/").content.decode()
    assert re.search(r"<strong>\s*Cambiar mi contraseña\s*</strong>", texto)


def test_el_acceso_parte_con_su_unico_h1(client):
    """WCAG 1.3.1: el lector de pantalla recorre los títulos en orden; el primero debe ser el h1."""
    texto = client.get("/accounts/login/").content.decode()
    assert re.findall(r"<h([1-6])", texto)[0] == "1"
    assert texto.count("<h1") == 1


def test_las_tarjetas_de_modulo_no_ponen_titulos_dentro_de_un_span(cliente_admin):
    """Un span solo admite texto y elementos en línea: un h3 dentro es HTML inválido."""
    assert "<span><h3>" not in cliente_admin.get("/").content.decode()
