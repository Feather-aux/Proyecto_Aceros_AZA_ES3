"""Confirmación antes de modificar, desactivar, cerrar o eliminar (SC-01).

El diálogo lo abre static/js/confirmar.js para cada <form data-confirmar="...">. Estas pruebas revisan
que cada acción que cambia datos lo declare, con un mensaje que nombra el registro afectado.
La regla de negocio sigue en el servidor: la confirmación solo evita un clic por error.
"""

import re

import pytest

from produccion.models import Lote
from recetas.models import Receta
from usuarios.models import Rol, Usuario

pytestmark = pytest.mark.django_db


@pytest.fixture
def cliente_admin(client):
    admin = Usuario.objects.create_user("admin@aza.cl", "Zx9qLm2vTb", nombre_completo="Admin Prueba",
                                        rol=Rol.objects.get(nombre=Rol.ADMINISTRADOR))
    client.force_login(admin)
    return client


@pytest.fixture
def receta():
    return Receta.objects.create(codigo="R-06", espesor_mm=6, materialidad="SAE 1008", limite_min=170, limite_max=190)


def formularios_con_confirmacion(html):
    """Mensajes de los formularios que piden confirmación."""
    return re.findall(r'<form[^>]*data-confirmar="([^"]+)"', html)


def test_el_marco_trae_el_dialogo_y_el_script(cliente_admin):
    html = cliente_admin.get("/").content.decode()
    assert 'id="dialogo-confirmacion"' in html
    assert "js/confirmar.js" in html
    assert html.count('id="dialogo-confirmacion"') == 1


def test_el_script_no_interpreta_el_mensaje_como_html():
    with open("static/js/confirmar.js", encoding="utf-8") as archivo:
        codigo = archivo.read()
    assert "textContent = mensaje" in codigo
    assert "innerHTML" not in codigo


def test_editar_un_usuario_pide_confirmacion(cliente_admin):
    ana = Usuario.objects.create_user("ana@aza.cl", "Zx9qLm2vTb", nombre_completo="Ana")
    mensajes = formularios_con_confirmacion(cliente_admin.get(f"/usuarios/{ana.pk}/editar/").content.decode())
    assert any("ana@aza.cl" in m for m in mensajes)


def test_crear_un_usuario_no_pide_confirmacion(cliente_admin):
    assert formularios_con_confirmacion(cliente_admin.get("/usuarios/nuevo/").content.decode()) == []


def test_cambiar_una_contrasena_pide_confirmacion(cliente_admin):
    ana = Usuario.objects.create_user("ana@aza.cl", "Zx9qLm2vTb", nombre_completo="Ana")
    html = cliente_admin.get(f"/usuarios/{ana.pk}/contrasena/").content.decode()
    assert any("¿Reemplazar la contraseña de ana@aza.cl?" in m for m in formularios_con_confirmacion(html))
    assert "data-confirmar-peligro" in html


def test_editar_y_deshabilitar_una_receta_piden_confirmacion(cliente_admin, receta):
    editar = formularios_con_confirmacion(cliente_admin.get(f"/recetas/{receta.pk}/editar/").content.decode())
    assert any("¿Guardar los cambios de la receta R-06?" in m for m in editar)
    lista = formularios_con_confirmacion(cliente_admin.get("/recetas/").content.decode())
    assert any("¿Deshabilitar la receta R-06?" in m for m in lista)


def test_cerrar_y_eliminar_un_lote_piden_confirmacion(cliente_admin, receta):
    lote = Lote.objects.create(codigo="L-001", receta=receta)
    mensajes = formularios_con_confirmacion(cliente_admin.get(f"/lotes/{lote.pk}/").content.decode())
    assert any("¿Cerrar el lote L-001?" in m for m in mensajes)
    assert any("¿Eliminar el lote L-001?" in m for m in mensajes)


def test_cambiar_el_umbral_pide_confirmacion(cliente_admin):
    mensajes = formularios_con_confirmacion(cliente_admin.get("/alertas/umbral/").content.decode())
    assert any("umbral" in m for m in mensajes)


def test_el_mensaje_escapa_los_datos_del_registro(cliente_admin):
    """Un nombre con comillas o etiquetas no rompe el atributo ni inyecta HTML."""
    raro = Usuario.objects.create_user('x"><script>@aza.cl', "Zx9qLm2vTb", nombre_completo="X")
    html = cliente_admin.get(f"/usuarios/{raro.pk}/editar/").content.decode()
    assert '"><script>' not in html
