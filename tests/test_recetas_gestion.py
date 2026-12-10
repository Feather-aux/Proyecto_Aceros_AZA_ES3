"""Pruebas de la gestión de recetas por el Administrador (CU-10 · RF-09 · HU08 · CP-17 · CP-20).

Grupos:
- Permisos: solo el Administrador entra; cambiar el estado exige POST.
- Crear: datos normalizados, habilitada o no, validaciones (RN-01) y auditoría.
- Editar: límites y materialidad, el código no cambia, auditoría solo de lo que cambió (CP-20).
- Habilitar y deshabilitar: los lotes conservan su receta (RN-03); operación idempotente.
- Listado: búsqueda, filtro por estado, cantidad de lotes y eficiencia.
"""

from decimal import Decimal

import pytest
from django.db import IntegrityError, connection
from django.test.utils import CaptureQueriesContext

from auditoria.models import AccionAuditoria, EventoAuditoria
from produccion.models import Lote
from recetas import gestion
from recetas.models import EstadoReceta, Receta
from usuarios.models import Rol, Usuario

pytestmark = pytest.mark.django_db

LISTA = "/recetas/"
NUEVA = "/recetas/nueva/"
DATOS = {"codigo": "r-06", "espesor_mm": "6", "materialidad": " sae  1008 ",
         "limite_min": "170", "limite_max": "190", "angulo_ideal": "180", "rendimiento_km": "7.5",
         "habilitada": "on"}
EXTRA = {"angulo_ideal": "180", "rendimiento_km": "7.5"}  # campos que pidió Robotic Systems (9-12-2026)


def crear_usuario(rol=Rol.OPERADOR):
    return Usuario.objects.create_user(f"{rol.lower()}@aza.cl", None, nombre_completo=f"Usuario {rol}",
                                       rol=Rol.objects.get(nombre=rol))


def crear_receta(codigo="R-06", **extra):
    datos = {"espesor_mm": Decimal(6), "materialidad": "SAE 1008",
             "limite_min": Decimal(170), "limite_max": Decimal(190), "rendimiento_km": Decimal("7.5")} | extra
    return Receta.objects.create(codigo=codigo, **datos)


def deshabilitada():
    return EstadoReceta.objects.get(nombre=EstadoReceta.DESHABILITADA)


def eventos(accion):
    return EventoAuditoria.objects.filter(entidad="receta", accion__nombre=accion)


@pytest.fixture
def admin():
    return crear_usuario(Rol.ADMINISTRADOR)


@pytest.fixture
def cliente_admin(client, admin):
    client.force_login(admin)
    return client


# ---------- Permisos ----------

@pytest.mark.parametrize("nombre_rol, codigo", [
    (Rol.OPERADOR, 403),
    (Rol.SUPERVISOR, 403),       # la matriz RBAC deja CU-10 solo al Administrador
    (Rol.ADMINISTRADOR, 200),
])
def test_solo_el_administrador_entra_a_la_gestion_de_recetas(client, nombre_rol, codigo):
    client.force_login(crear_usuario(nombre_rol))
    assert client.get(LISTA).status_code == codigo
    assert client.get(NUEVA).status_code == codigo


def test_un_supervisor_tampoco_puede_deshabilitar_por_post(client):
    receta = crear_receta()
    client.force_login(crear_usuario(Rol.SUPERVISOR))
    assert client.post(f"/recetas/{receta.pk}/estado/", {"habilitada": "0"}).status_code == 403
    assert Receta.objects.get(pk=receta.pk).habilitada


def test_sin_sesion_se_pide_iniciar_sesion(client):
    respuesta = client.get(LISTA)
    assert respuesta.status_code == 302
    assert respuesta.url.startswith("/accounts/login/")


def test_cambiar_estado_solo_acepta_post(cliente_admin):
    assert cliente_admin.get(f"/recetas/{crear_receta().pk}/estado/").status_code == 405


def test_una_receta_inexistente_da_404(cliente_admin):
    assert cliente_admin.get("/recetas/9999/editar/").status_code == 404


# ---------- Crear ----------

def test_crear_una_receta(cliente_admin, admin):
    respuesta = cliente_admin.post(NUEVA, DATOS)
    assert respuesta.status_code == 302
    receta = Receta.objects.get()
    assert (receta.codigo, receta.materialidad, receta.habilitada) == ("R-06", "SAE 1008", True)
    assert (receta.limite_min, receta.limite_max) == (170, 190)

    evento = eventos(AccionAuditoria.CREACION).get()
    assert evento.usuario == admin
    assert evento.entidad_id == receta.pk
    assert evento.valor_nuevo["limite_min"] == "170.00"  # la foto muestra lo guardado
    assert evento.valor_nuevo["estado"] == EstadoReceta.HABILITADA


def test_crear_una_receta_deshabilitada(cliente_admin):
    """CU-10, paso 5: «Opcionalmente, marca la receta como habilitada»."""
    cliente_admin.post(NUEVA, DATOS | {"habilitada": ""})
    assert not Receta.objects.get().habilitada


@pytest.mark.parametrize("limite_min, limite_max", [("190", "170"), ("180", "180")])
def test_rn01_se_muestra_junto_al_campo(cliente_admin, limite_min, limite_max):
    """CP-17 y CU-10, flujo alternativo 1: se rechaza y el error queda junto al límite mínimo."""
    respuesta = cliente_admin.post(NUEVA, DATOS | {"limite_min": limite_min, "limite_max": limite_max})
    assert respuesta.status_code == 200
    errores = respuesta.context["formulario"].errors
    assert errores["limite_min"] == ["El límite mínimo debe ser menor que el límite máximo."]
    assert not Receta.objects.exists()
    assert not EventoAuditoria.objects.exists()


@pytest.mark.parametrize("campo, valor", [
    ("limite_min", "-1"), ("limite_max", "361"), ("espesor_mm", "0"), ("espesor_mm", "abc"),
    ("limite_min", "170.123"),  # más de 2 decimales
    ("limite_max", "360"),      # [0, 360): igual que la inspección (ES2 §6.4)
])
def test_valores_fuera_de_rango_se_rechazan_en_el_formulario(cliente_admin, campo, valor):
    respuesta = cliente_admin.post(NUEVA, DATOS | {campo: valor})
    assert campo in respuesta.context["formulario"].errors
    assert not Receta.objects.exists()


def test_no_se_repite_un_codigo_aunque_cambien_las_mayusculas(cliente_admin):
    crear_receta("R-06")
    respuesta = cliente_admin.post(NUEVA, DATOS | {"codigo": " r-06 "})
    assert respuesta.context["formulario"].errors["codigo"] == ["Ya existe una receta con este código."]
    assert Receta.objects.count() == 1


def test_los_campos_obligatorios_se_validan(cliente_admin):
    respuesta = cliente_admin.post(NUEVA, {})
    errores = respuesta.context["formulario"].errors
    assert set(errores) == {"codigo", "espesor_mm", "materialidad", "limite_min", "limite_max",
                            "angulo_ideal", "rendimiento_km"}


# ---------- Editar (CP-20) ----------

def test_editar_los_limites_queda_auditado_solo_con_lo_que_cambio(cliente_admin, admin):
    """CP-20: «Modificar una receta como Administrador» deja el evento en la bitácora."""
    receta = crear_receta()
    respuesta = cliente_admin.post(f"/recetas/{receta.pk}/editar/", {
        "espesor_mm": "6", "materialidad": "SAE 1008", "limite_min": "172.5", "limite_max": "190", **EXTRA})
    assert respuesta.status_code == 302
    receta.refresh_from_db()
    assert receta.limite_min == Decimal("172.50")

    evento = eventos(AccionAuditoria.MODIFICACION).get()
    assert evento.usuario == admin
    assert evento.valor_previo == {"limite_min": "170.00"}
    assert evento.valor_nuevo == {"limite_min": "172.50"}


def test_guardar_sin_cambios_no_deja_evento(cliente_admin):
    receta = crear_receta()
    cliente_admin.post(f"/recetas/{receta.pk}/editar/", {
        "espesor_mm": "6.00", "materialidad": "sae 1008", "limite_min": "170", "limite_max": "190.0",
        "angulo_ideal": "180.00", "rendimiento_km": "7.50"})
    assert not eventos(AccionAuditoria.MODIFICACION).exists()


def test_el_formulario_de_edicion_trae_los_datos_y_no_el_codigo(cliente_admin):
    receta = crear_receta(limite_min=Decimal("171.25"))
    respuesta = cliente_admin.get(f"/recetas/{receta.pk}/editar/")
    formulario = respuesta.context["formulario"]
    assert "codigo" not in formulario.fields
    assert formulario.initial["limite_min"] == Decimal("171.25")
    assert 'value="171.25"' in respuesta.content.decode()  # el input numérico usa punto decimal


def test_un_post_con_codigo_no_cambia_el_codigo(cliente_admin):
    receta = crear_receta("R-06")
    cliente_admin.post(f"/recetas/{receta.pk}/editar/", {
        "codigo": "R-99", "espesor_mm": "6", "materialidad": "SAE 1008", "limite_min": "170", "limite_max": "190",
        **EXTRA})
    assert Receta.objects.get(pk=receta.pk).codigo == "R-06"


def test_rn01_tambien_se_valida_al_editar(cliente_admin):
    receta = crear_receta()
    respuesta = cliente_admin.post(f"/recetas/{receta.pk}/editar/", {
        "espesor_mm": "6", "materialidad": "SAE 1008", "limite_min": "195", "limite_max": "190", **EXTRA})
    assert "limite_min" in respuesta.context["formulario"].errors
    receta.refresh_from_db()
    assert receta.limite_min == 170


# ---------- Ángulo ideal y rendimiento (Robotic Systems, 9-12-2026) ----------

def test_la_receta_guarda_angulo_ideal_y_rendimiento(cliente_admin):
    cliente_admin.post(NUEVA, DATOS | {"angulo_ideal": "178.5", "rendimiento_km": "8"})
    receta = Receta.objects.get()
    assert (receta.angulo_ideal, receta.rendimiento_km) == (Decimal("178.50"), Decimal("8.00"))
    assert eventos(AccionAuditoria.CREACION).get().valor_nuevo["angulo_ideal"] == "178.50"


@pytest.mark.parametrize("ideal", ["169.99", "190.01"])
def test_el_angulo_ideal_debe_quedar_dentro_de_los_limites(cliente_admin, ideal):
    respuesta = cliente_admin.post(NUEVA, DATOS | {"angulo_ideal": ideal})
    assert respuesta.context["formulario"].errors["angulo_ideal"] == [
        "El ángulo ideal debe estar entre el límite mínimo y el máximo."]
    assert not Receta.objects.exists()


@pytest.mark.parametrize("campo", ["angulo_ideal", "rendimiento_km"])
def test_ambos_campos_son_obligatorios_en_el_formulario(cliente_admin, campo):
    respuesta = cliente_admin.post(NUEVA, {k: v for k, v in DATOS.items() if k != campo})
    assert campo in respuesta.context["formulario"].errors


def test_sin_angulo_ideal_el_modelo_usa_el_centro_del_rango():
    assert Receta.objects.create(codigo="R-08", espesor_mm=8, materialidad="SAE 1010",
                                 limite_min=Decimal("160"), limite_max=Decimal("185")).angulo_ideal == Decimal("172.50")


def test_la_base_rechaza_un_angulo_ideal_fuera_de_los_limites():
    receta = crear_receta()
    with pytest.raises(IntegrityError):
        Receta.objects.filter(pk=receta.pk).update(angulo_ideal=Decimal("200"))


def test_el_listado_muestra_ideal_y_rendimiento(cliente_admin):
    crear_receta(angulo_ideal=Decimal("181"))
    html = cliente_admin.get(LISTA).content.decode()
    assert "km / palanquilla" in html and "181,00" in html and "7,50" in html


# ---------- Habilitar y deshabilitar (RN-03) ----------

def test_deshabilitar_conserva_los_lotes_y_queda_auditado(cliente_admin, admin):
    receta = crear_receta()
    lote = Lote.objects.create(codigo="L-001", receta=receta)
    respuesta = cliente_admin.post(f"/recetas/{receta.pk}/estado/", {"habilitada": "0"}, follow=True)
    assert "Los 1 lote(s) que ya la usan la conservan." in respuesta.content.decode()

    assert not Receta.objects.get(pk=receta.pk).habilitada
    assert Lote.objects.get(pk=lote.pk).receta == receta  # RN-03
    evento = eventos(AccionAuditoria.DESACTIVACION).get()
    assert (evento.valor_previo, evento.valor_nuevo) == ({"estado": "Habilitada"}, {"estado": "Deshabilitada"})


def test_habilitar_de_nuevo(cliente_admin):
    receta = crear_receta(estado=deshabilitada())
    cliente_admin.post(f"/recetas/{receta.pk}/estado/", {"habilitada": "1"})
    assert Receta.objects.get(pk=receta.pk).habilitada
    assert eventos(AccionAuditoria.ACTIVACION).count() == 1


def test_pedir_el_mismo_estado_no_hace_nada(admin):
    receta = crear_receta()
    gestion.cambiar_estado(receta, True, por=admin)
    assert not EventoAuditoria.objects.exists()


# ---------- Listado ----------

def test_busqueda_y_filtro_por_estado(cliente_admin):
    crear_receta("R-08", materialidad="SAE 1010", estado=deshabilitada())  # se crea primero a propósito:
    crear_receta("R-06", materialidad="SAE 1008")                           # el listado debe ordenar por código

    def codigos(parametros):
        return [r.codigo for r in cliente_admin.get(LISTA, parametros).context["pagina"]]

    assert codigos({"q": "1010"}) == ["R-08"]
    assert codigos({"q": "r-0"}) == ["R-06", "R-08"]
    assert codigos({"estado": deshabilitada().pk}) == ["R-08"]


def test_el_listado_muestra_la_cantidad_de_lotes(cliente_admin):
    receta = crear_receta()
    for codigo in ["L-001", "L-002"]:
        Lote.objects.create(codigo=codigo, receta=receta)
    assert cliente_admin.get(LISTA).context["pagina"][0].cantidad_lotes == 2


def test_la_cantidad_de_consultas_no_crece_con_las_recetas(cliente_admin):
    """Se cuenta con 1 receta y con 10: si hubiera una consulta por fila, la segunda cifra sería mayor."""
    def consultas_del_listado():
        with CaptureQueriesContext(connection) as capturadas:
            cliente_admin.get(LISTA)
        return len(capturadas)

    crear_receta("R-00")
    con_una = consultas_del_listado()
    for numero in range(1, 10):
        crear_receta(f"R-{numero:02}", estado=deshabilitada() if numero % 2 else None)
    assert consultas_del_listado() == con_una
