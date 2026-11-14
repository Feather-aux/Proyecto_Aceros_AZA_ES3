"""Las páginas con sesión iniciada comparten el marco layout/app.html.

Así todas tienen los mismos márgenes, el menú y los mensajes en el mismo lugar,
sin repetir ese HTML en cada plantilla.
"""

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
        "limite_min": "160", "limite_max": "185", "habilitada": "on",
    }, follow=True)
    texto = respuesta.content.decode()
    assert texto.count("Receta R-08 creada.") == 1
    assert texto.index("Receta R-08 creada.") < texto.index("<h1")  # arriba del título, como en monitoreo
