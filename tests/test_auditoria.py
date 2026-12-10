"""Pruebas del módulo de auditoría (RF-20 · RN-08 · CU-15 · CP-20 y CP-21).

Tres grupos:
- El servicio registrar() y sus ayudantes.
- La inmutabilidad de la bitácora, en el modelo y en la base de datos.
- La pantalla de consulta: permisos, filtros y paginación.
"""

from datetime import UTC, datetime
from decimal import Decimal
from unittest import mock

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.db import DatabaseError, connection, transaction
from django.db.models import ProtectedError
from django.test import RequestFactory

from auditoria.models import AccionAuditoria, BitacoraInmutable, EventoAuditoria
from auditoria.servicios import instantanea, registrar, solo_cambios
from usuarios.models import Rol, Usuario

pytestmark = pytest.mark.django_db

CLAVE = "Zx9qLm2vTb"
LISTA = "/auditoria/"


def crear(rol=Rol.ADMINISTRADOR, email=None):
    return Usuario.objects.create_user(
        email or f"{rol.lower()}@aza.cl", CLAVE,
        nombre_completo=f"Usuario {rol}", rol=Rol.objects.get(nombre=rol),
    )


@pytest.fixture
def admin():
    return crear(Rol.ADMINISTRADOR)


def evento_en(fecha, usuario, accion=AccionAuditoria.CREACION, entidad="usuario"):
    """Crea un evento con una fecha controlada (ocurrido_en usa auto_now_add)."""
    with mock.patch("django.utils.timezone.now", return_value=fecha):
        return registrar(usuario, accion, entidad, 1, despues={"x": 1})


# ---------- Catálogo ----------

def test_el_catalogo_de_acciones_coincide_con_las_constantes():
    nombres = set(AccionAuditoria.objects.values_list("nombre", flat=True))
    assert nombres == {AccionAuditoria.CREACION, AccionAuditoria.MODIFICACION,
                       AccionAuditoria.ACTIVACION, AccionAuditoria.DESACTIVACION,
                       AccionAuditoria.CIERRE, AccionAuditoria.ELIMINACION, AccionAuditoria.EXPORTACION,
                       AccionAuditoria.CONSULTA}


# ---------- Servicio registrar() ----------

def test_registrar_una_creacion_guarda_todo_el_evento(admin):
    peticion = RequestFactory().get("/", REMOTE_ADDR="10.0.0.7")
    evento = registrar(admin, AccionAuditoria.CREACION, "receta", 42,
                       despues={"codigo": "R-01", "limite_min": Decimal("2.50")}, request=peticion)

    evento.refresh_from_db()
    assert evento.usuario == admin
    assert evento.accion.nombre == AccionAuditoria.CREACION
    assert (evento.entidad, evento.entidad_id) == ("receta", 42)
    assert evento.valor_previo is None
    assert evento.valor_nuevo == {"codigo": "R-01", "limite_min": "2.50"}  # el decimal se guarda como texto
    assert evento.ip_origen == "10.0.0.7"
    assert evento.ocurrido_en is not None


def test_una_modificacion_guarda_solo_lo_que_cambio(admin):
    antes = {"nombre": "Ana", "rol": "Operador", "estado": "Activo"}
    despues = {"nombre": "Ana", "rol": "Supervisor", "estado": "Activo"}
    evento = registrar(admin, AccionAuditoria.MODIFICACION, "usuario", 7, antes=antes, despues=despues)
    assert evento.valor_previo == {"rol": "Operador"}
    assert evento.valor_nuevo == {"rol": "Supervisor"}


def test_una_modificacion_sin_cambios_no_se_registra(admin):
    datos = {"nombre": "Ana"}
    assert registrar(admin, AccionAuditoria.MODIFICACION, "usuario", 7, antes=datos, despues=dict(datos)) is None
    assert EventoAuditoria.objects.count() == 0


def test_una_accion_desconocida_es_un_error_de_programacion(admin):
    with pytest.raises(ImproperlyConfigured):
        registrar(admin, "Borrado", "usuario", 7)


def test_sin_peticion_no_hay_ip(admin):
    assert registrar(admin, AccionAuditoria.CREACION, "usuario", 7).ip_origen is None


def test_instantanea_copia_solo_los_campos_pedidos(admin):
    datos = instantanea(admin, ["email", "rol"])
    assert datos == {"email": "administrador@aza.cl", "rol": "Administrador"}  # la FK queda como texto
    assert "password" not in datos


def test_solo_cambios_con_una_creacion_devuelve_todo():
    assert solo_cambios(None, {"a": 1}) == (None, {"a": 1})


# ---------- Inmutabilidad (RN-08, CP-21) ----------

def test_un_evento_guardado_no_se_puede_modificar(admin):
    evento = registrar(admin, AccionAuditoria.CREACION, "usuario", 7)
    evento.entidad = "otra cosa"
    with pytest.raises(BitacoraInmutable):
        evento.save()


def test_un_evento_no_se_puede_borrar(admin):
    evento = registrar(admin, AccionAuditoria.CREACION, "usuario", 7)
    with pytest.raises(BitacoraInmutable):
        evento.delete()


def test_tampoco_con_operaciones_masivas(admin):
    registrar(admin, AccionAuditoria.CREACION, "usuario", 7)
    with pytest.raises(BitacoraInmutable):
        EventoAuditoria.objects.all().update(entidad="x")
    with pytest.raises(BitacoraInmutable):
        EventoAuditoria.objects.all().delete()
    assert EventoAuditoria.objects.count() == 1


@pytest.mark.skipif(connection.vendor != "postgresql", reason="el trigger solo existe en PostgreSQL")
def test_el_trigger_rechaza_sql_escrito_a_mano(admin):
    """Ni siquiera un UPDATE o DELETE directo en SQL, por fuera de Django, puede alterar la bitácora."""
    evento = registrar(admin, AccionAuditoria.CREACION, "usuario", 7)
    for sql in ("UPDATE evento_auditoria SET entidad = 'x' WHERE id = %s",
                "DELETE FROM evento_auditoria WHERE id = %s"):
        with pytest.raises(DatabaseError, match="solo escritura"), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(sql, [evento.pk])
    evento.refresh_from_db()
    assert evento.entidad == "usuario"


def test_un_usuario_con_eventos_no_se_puede_borrar(admin):
    registrar(admin, AccionAuditoria.CREACION, "usuario", 7)
    with pytest.raises(ProtectedError):
        admin.delete()


# ---------- Uso real: la recuperación de contraseña queda auditada ----------

def test_restablecer_la_contrasena_queda_en_la_bitacora(client):
    import re

    from django.core import mail

    usuario = crear(Rol.OPERADOR, "ana@aza.cl")
    client.post("/accounts/recuperar/", {"email": "ana@aza.cl"})
    token = re.search(r"/accounts/recuperar/([\w-]+)/", mail.outbox[-1].body).group(1)
    claves = {"new_password1": "Acero2026Planta", "new_password2": "Acero2026Planta"}
    client.post(f"/accounts/recuperar/{token}/", claves, REMOTE_ADDR="192.168.1.20")

    evento = EventoAuditoria.objects.get()
    assert evento.usuario == usuario
    assert evento.accion.nombre == AccionAuditoria.MODIFICACION
    assert (evento.entidad, evento.entidad_id) == ("usuario", usuario.pk)
    assert evento.ip_origen == "192.168.1.20"
    # Nunca se guarda una contraseña ni su hash en la bitácora.
    texto = str(evento.valor_previo) + str(evento.valor_nuevo)
    assert "Acero2026Planta" not in texto
    assert "pbkdf2" not in texto


# ---------- Pantalla de consulta ----------

@pytest.mark.parametrize("rol, codigo", [
    (Rol.ADMINISTRADOR, 200),
    (Rol.SUPERVISOR, 403),
    (Rol.OPERADOR, 403),
])
def test_solo_el_administrador_consulta_la_bitacora(client, rol, codigo):
    client.force_login(crear(rol))
    assert client.get(LISTA).status_code == codigo


def test_sin_sesion_se_pide_iniciar_sesion(client):
    respuesta = client.get(LISTA)
    assert respuesta.status_code == 302
    assert respuesta.url.startswith("/accounts/login/")


def test_no_hay_forma_de_modificar_por_la_web(client, admin):
    # CP-21: la única ruta es de lectura; un POST se rechaza y no existen rutas de edición o borrado.
    client.force_login(admin)
    evento = registrar(admin, AccionAuditoria.CREACION, "usuario", 7)
    assert client.post(LISTA, {"entidad": "x"}).status_code == 405
    assert client.get(f"/auditoria/{evento.pk}/editar/").status_code == 404
    assert client.get(f"/auditoria/{evento.pk}/borrar/").status_code == 404


def test_la_lista_muestra_quien_que_y_los_cambios(client, admin):
    # CP-20: «aparece un registro con usuario, fecha, valor anterior y nuevo».
    registrar(admin, AccionAuditoria.MODIFICACION, "receta", 3,
              antes={"limite_max": "45.0"}, despues={"limite_max": "47.5"})
    client.force_login(admin)
    html = client.get(LISTA).content.decode()
    assert "administrador@aza.cl" in html
    assert "Modificación" in html
    assert "receta #3" in html
    assert "45.0 → 47.5" in html


def test_filtrar_por_accion_y_por_entidad(client, admin):
    registrar(admin, AccionAuditoria.CREACION, "usuario", 1)
    registrar(admin, AccionAuditoria.DESACTIVACION, "usuario", 2)
    registrar(admin, AccionAuditoria.CREACION, "receta", 3)
    client.force_login(admin)

    desactivacion = AccionAuditoria.objects.get(nombre=AccionAuditoria.DESACTIVACION)
    assert client.get(LISTA, {"accion": desactivacion.pk}).context["pagina"].paginator.count == 1
    assert client.get(LISTA, {"entidad": "receta"}).context["pagina"].paginator.count == 1


def test_filtrar_por_rango_de_fechas(client, admin):
    evento_en(datetime(2026, 11, 1, 15, 0, tzinfo=UTC), admin)
    evento_en(datetime(2026, 11, 5, 15, 0, tzinfo=UTC), admin)
    evento_en(datetime(2026, 11, 9, 15, 0, tzinfo=UTC), admin)
    client.force_login(admin)
    respuesta = client.get(LISTA, {"desde": "2026-11-02", "hasta": "2026-11-08"})
    assert respuesta.context["pagina"].paginator.count == 1


def test_una_fecha_desde_posterior_a_hasta_muestra_un_error(client, admin):
    # ES2 §4.1: «una fecha inicial posterior a la final produce validación».
    client.force_login(admin)
    html = client.get(LISTA, {"desde": "2026-11-09", "hasta": "2026-11-01"}).content.decode()
    assert "no puede ser posterior" in html


def test_la_paginacion_conserva_los_filtros(client, admin):
    for i in range(30):
        registrar(admin, AccionAuditoria.CREACION, "usuario", i)
    client.force_login(admin)

    primera = client.get(LISTA, {"entidad": "usuario"})
    assert len(primera.context["filas"]) == 25
    assert "entidad=usuario" in primera.content.decode()  # el enlace «Siguiente» mantiene el filtro
    assert len(client.get(LISTA, {"entidad": "usuario", "pagina": 2}).context["filas"]) == 5


def test_la_consulta_no_crece_con_la_cantidad_de_eventos(client, admin, django_assert_max_num_queries):
    """select_related: el usuario y la acción vienen en la misma consulta, no una por fila."""
    for i in range(20):
        registrar(admin, AccionAuditoria.CREACION, "usuario", i)
    client.force_login(admin)
    # 11 = 10 de la página + 1 COUNT fijo de la insignia «cuentas bloqueadas» del menú (Robotic Systems).
    with django_assert_max_num_queries(11):
        client.get(LISTA)
