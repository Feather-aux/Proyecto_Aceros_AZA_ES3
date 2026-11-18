"""Pruebas de la gestión de lotes por el Administrador (CU-14 · RF-10 · HU12 · CP-19).

Grupos:
- Permisos: solo el Administrador entra; las acciones de cambio exigen POST.
- Crear: lote abierto con receta habilitada (RN-03), turno, evento «Apertura» y auditoría.
- Cerrar: fecha de cierre, evento «Cierre», auditoría y efecto sobre la ingesta (RN-06).
- Eliminar: solo un lote sin batches; con batches se rechaza y se conserva (CP-19).
- Listado y detalle: filtros, cantidad de batches, bitácora y eficiencia.
"""

from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from auditoria.models import AccionAuditoria, EventoAuditoria
from produccion import gestion
from produccion.models import Batch, EstadoLote, EventoLote, Lote, TipoEventoLote, Turno
from produccion.servicios import LoteCerrado, obtener_o_crear_batch, registrar_evento_lote
from recetas.models import EstadoReceta, Receta
from usuarios.models import EstadoUsuario, Rol, Usuario

pytestmark = pytest.mark.django_db

LISTA = "/lotes/"
NUEVO = "/lotes/nuevo/"


def crear_usuario(rol=Rol.OPERADOR, email=None, nombre=None):
    return Usuario.objects.create_user(email or f"{rol.lower()}@aza.cl", None,
                                       nombre_completo=nombre or f"Usuario {rol}", rol=Rol.objects.get(nombre=rol))


def crear_receta(codigo="R-06", habilitada=True):
    nombre = EstadoReceta.HABILITADA if habilitada else EstadoReceta.DESHABILITADA
    return Receta.objects.create(codigo=codigo, espesor_mm=6, materialidad="SAE 1008", limite_min=170,
                                 limite_max=190, estado=EstadoReceta.objects.get(nombre=nombre))


def crear_lote(codigo="L-001", receta=None, **extra):
    return Lote.objects.create(codigo=codigo, receta=receta or crear_receta(), **extra)


def auditoria(accion):
    return EventoAuditoria.objects.filter(entidad="lote", accion__nombre=accion)


@pytest.fixture
def admin():
    return crear_usuario(Rol.ADMINISTRADOR, nombre="Gustavo Quezada")


@pytest.fixture
def cliente_admin(client, admin):
    client.force_login(admin)
    return client


# ---------- Permisos ----------

@pytest.mark.parametrize("nombre_rol, codigo", [
    (Rol.OPERADOR, 403),
    (Rol.SUPERVISOR, 403),       # la matriz RBAC deja CU-14 solo al Administrador
    (Rol.ADMINISTRADOR, 200),
])
def test_solo_el_administrador_entra_a_la_gestion_de_lotes(client, nombre_rol, codigo):
    client.force_login(crear_usuario(nombre_rol))
    assert client.get(LISTA).status_code == codigo
    assert client.get(NUEVO).status_code == codigo


def test_un_supervisor_tampoco_puede_cerrar_por_post(client):
    lote = crear_lote()
    client.force_login(crear_usuario(Rol.SUPERVISOR))
    assert client.post(f"/lotes/{lote.pk}/cerrar/").status_code == 403
    assert Lote.objects.get(pk=lote.pk).abierto


def test_sin_sesion_se_pide_iniciar_sesion(client):
    respuesta = client.get(LISTA)
    assert respuesta.status_code == 302
    assert respuesta.url.startswith("/accounts/login/")


@pytest.mark.parametrize("accion", ["cerrar", "eliminar"])
def test_cerrar_y_eliminar_solo_aceptan_post(cliente_admin, accion):
    lote = crear_lote()
    assert cliente_admin.get(f"/lotes/{lote.pk}/{accion}/").status_code == 405
    assert Lote.objects.filter(pk=lote.pk, estado__nombre=EstadoLote.ABIERTO).exists()


def test_un_lote_inexistente_da_404(cliente_admin):
    assert cliente_admin.get("/lotes/9999/").status_code == 404


# ---------- Crear (RF-10, HU12, RN-03) ----------

def test_crear_un_lote(cliente_admin, admin):
    receta = crear_receta()
    operador = crear_usuario(Rol.OPERADOR, nombre="Ana Pérez")
    respuesta = cliente_admin.post(NUEVO, {"codigo": " l-2026-001 ", "receta": receta.pk, "usuario": operador.pk})

    lote = Lote.objects.get()
    assert respuesta.status_code == 302
    assert respuesta.url == f"/lotes/{lote.pk}/"
    assert (lote.codigo, lote.receta, lote.usuario, lote.abierto) == ("L-2026-001", receta, operador, True)
    assert lote.turno == Turno.de_la_hora(lote.fecha_inicio)

    apertura = lote.eventos.get(tipo__nombre=TipoEventoLote.APERTURA)
    assert apertura.usuario == admin
    # SC-01: el operador elegido queda a cargo desde la apertura (abre su turno).
    turno = lote.asignaciones.get()
    assert (turno.operador, turno.inicio, turno.fin, turno.abierta_por) == (operador, lote.fecha_inicio, None, admin)
    assert lote.eventos.filter(tipo__nombre=TipoEventoLote.INICIO_TURNO).count() == 1

    evento = auditoria(AccionAuditoria.CREACION).get(entidad="lote")
    assert evento.usuario == admin
    assert evento.entidad_id == lote.pk
    assert evento.valor_nuevo["receta"] == str(receta)
    assert evento.valor_nuevo["estado"] == "Abierto"


def test_el_operador_a_cargo_es_opcional(cliente_admin):
    cliente_admin.post(NUEVO, {"codigo": "L-001", "receta": crear_receta().pk, "usuario": ""})
    assert Lote.objects.get().usuario is None


def test_solo_se_ofrecen_las_recetas_habilitadas(cliente_admin):
    habilitada, deshabilitada = crear_receta("R-06"), crear_receta("R-08", habilitada=False)
    opciones = cliente_admin.get(NUEVO).context["formulario"].fields["receta"].queryset
    assert list(opciones) == [habilitada]
    assert deshabilitada not in opciones


def test_una_receta_deshabilitada_se_rechaza_aunque_se_envie_a_mano(cliente_admin):
    """RN-03: un POST hecho a mano con una receta deshabilitada no crea el lote."""
    receta = crear_receta(habilitada=False)
    respuesta = cliente_admin.post(NUEVO, {"codigo": "L-001", "receta": receta.pk})
    assert "receta" in respuesta.context["formulario"].errors
    assert not Lote.objects.exists()


def test_el_servicio_tambien_exige_una_receta_habilitada(admin):
    """La regla vive en el servicio: protege también cualquier vía que no sea este formulario."""
    with pytest.raises(gestion.OperacionNoPermitida):
        gestion.crear_lote("L-001", crear_receta(habilitada=False), None, por=admin)
    assert not Lote.objects.exists()
    assert not EventoAuditoria.objects.exists()


def test_solo_se_ofrecen_operadores_activos(cliente_admin):
    activo = crear_usuario(Rol.OPERADOR, "ana@aza.cl", "Ana Pérez")
    inactivo = crear_usuario(Rol.OPERADOR, "luis@aza.cl", "Luis Rojas")
    inactivo.estado = EstadoUsuario.objects.get(nombre=EstadoUsuario.INACTIVO)
    inactivo.save()
    crear_usuario(Rol.SUPERVISOR, "sara@aza.cl", "Sara Díaz")
    campo = cliente_admin.get(NUEVO).context["formulario"].fields["usuario"]
    assert list(campo.queryset) == [activo]
    assert campo.label_from_instance(activo) == "Ana Pérez"  # se muestra el nombre, no el correo


def test_no_se_repite_un_codigo_aunque_cambien_las_mayusculas(cliente_admin):
    receta = crear_receta()
    crear_lote("L-001", receta)
    respuesta = cliente_admin.post(NUEVO, {"codigo": "l-001", "receta": receta.pk})
    assert respuesta.context["formulario"].errors["codigo"] == ["Ya existe un lote con este código."]
    assert Lote.objects.count() == 1


# ---------- Cerrar (RN-06) ----------

def test_cerrar_un_lote(cliente_admin, admin):
    lote = crear_lote()
    respuesta = cliente_admin.post(f"/lotes/{lote.pk}/cerrar/", follow=True)
    assert "quedó cerrado" in respuesta.content.decode()

    lote.refresh_from_db()
    assert not lote.abierto
    assert timezone.now() - lote.fecha_cierre < timedelta(minutes=1)
    assert lote.eventos.get(tipo__nombre=TipoEventoLote.CIERRE).usuario == admin

    evento = auditoria(AccionAuditoria.CIERRE).get()
    assert evento.valor_previo == {"estado": "Abierto", "fecha_cierre": None}
    assert evento.valor_nuevo["estado"] == "Cerrado"


def test_un_lote_cerrado_no_admite_batches_nuevos(admin):
    """RN-06 de punta a punta: lo que cierra la pantalla lo respeta la ingesta."""
    lote = gestion.cerrar_lote(crear_lote(), por=admin)
    with pytest.raises(LoteCerrado):
        obtener_o_crear_batch(lote, "B-001", timezone.now())


def test_cerrar_dos_veces_no_duplica_el_cierre(cliente_admin):
    lote = crear_lote()
    cliente_admin.post(f"/lotes/{lote.pk}/cerrar/")
    respuesta = cliente_admin.post(f"/lotes/{lote.pk}/cerrar/", follow=True)
    assert "ya está cerrado" in respuesta.content.decode()
    assert lote.eventos.filter(tipo__nombre=TipoEventoLote.CIERRE).count() == 1
    assert auditoria(AccionAuditoria.CIERRE).count() == 1


# ---------- Eliminar (HU12, CP-19) ----------

def test_eliminar_un_lote_sin_batches(cliente_admin, admin):
    lote = gestion.crear_lote("L-ERROR", crear_receta(), None, por=admin)
    pk = lote.pk
    respuesta = cliente_admin.post(f"/lotes/{pk}/eliminar/")
    assert respuesta.status_code == 302
    assert respuesta.url == LISTA
    assert not Lote.objects.filter(pk=pk).exists()
    assert not EventoLote.objects.exists()  # su «Apertura» se va con él

    evento = auditoria(AccionAuditoria.ELIMINACION).get()
    assert evento.entidad_id == pk
    assert evento.valor_previo["codigo"] == "L-ERROR"  # queda constancia de que existió


def test_un_lote_con_batches_no_se_elimina(cliente_admin):
    """CP-19 y HU12: «el sistema rechaza la operación para no perder trazabilidad»."""
    lote = crear_lote()
    Batch.objects.create(lote=lote, codigo_externo="B-001", timestamp_gatillo=timezone.now())
    respuesta = cliente_admin.post(f"/lotes/{lote.pk}/eliminar/", follow=True)
    assert "no se puede eliminar" in respuesta.content.decode()
    assert Lote.objects.filter(pk=lote.pk).exists()
    assert not auditoria(AccionAuditoria.ELIMINACION).exists()


def test_el_boton_eliminar_solo_aparece_sin_batches(cliente_admin):
    lote = crear_lote()
    assert "Eliminar lote" in cliente_admin.get(f"/lotes/{lote.pk}/").content.decode()
    Batch.objects.create(lote=lote, codigo_externo="B-001", timestamp_gatillo=timezone.now())
    assert "Eliminar lote" not in cliente_admin.get(f"/lotes/{lote.pk}/").content.decode()


# ---------- Listado y detalle ----------

def test_busqueda_y_filtros(cliente_admin, admin):
    r06, r08 = crear_receta("R-06"), crear_receta("R-08")
    crear_lote("L-001", r06)
    crear_lote("L-002", r08)
    gestion.cerrar_lote(crear_lote("X-003", r06), por=admin)

    def codigos(parametros):
        return [lote.codigo for lote in cliente_admin.get(LISTA, parametros).context["pagina"]]

    assert codigos({"q": "l-0"}) == ["L-002", "L-001"]  # los más recientes primero
    assert codigos({"receta": r06.pk}) == ["X-003", "L-001"]
    assert codigos({"estado": EstadoLote.objects.get(nombre=EstadoLote.CERRADO).pk}) == ["X-003"]


def test_el_listado_muestra_la_cantidad_de_batches(cliente_admin):
    lote = crear_lote()
    for codigo in ["B-001", "B-002"]:
        Batch.objects.create(lote=lote, codigo_externo=codigo, timestamp_gatillo=timezone.now())
    assert cliente_admin.get(LISTA).context["pagina"][0].cantidad_batches == 2


def test_el_detalle_muestra_la_bitacora_en_orden(cliente_admin, admin):
    lote = gestion.crear_lote("L-001", crear_receta(), None, por=admin)
    registrar_evento_lote(lote, TipoEventoLote.OBSERVACION, "Cambio de rodillo")  # sin usuario: el sistema
    html = cliente_admin.get(f"/lotes/{lote.pk}/").content.decode()
    assert html.index("Apertura") < html.index("Observación")
    assert "Cambio de rodillo" in html
    assert "Sistema" in html


def test_la_cantidad_de_consultas_no_crece_con_los_lotes(cliente_admin):
    """Se cuenta con 1 lote y con 10: si hubiera una consulta por fila, la segunda cifra sería mayor."""
    def consultas_del_listado():
        with CaptureQueriesContext(connection) as capturadas:
            cliente_admin.get(LISTA)
        return len(capturadas)

    receta, operador = crear_receta(), crear_usuario(Rol.OPERADOR)
    crear_lote("L-000", receta, usuario=operador)
    con_uno = consultas_del_listado()
    for numero in range(1, 10):
        crear_lote(f"L-{numero:03}", receta, usuario=operador if numero % 2 else None)
    assert consultas_del_listado() == con_uno
