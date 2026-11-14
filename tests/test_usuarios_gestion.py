"""Pruebas de la gestión de usuarios por el Administrador (CU-11 · RF-05 · HU09 · CP-23).

Grupos:
- Permisos: solo el Administrador entra y las acciones de cambio exigen POST.
- Crear: cuenta activa sin contraseña, enlace de bienvenida y auditoría.
- Editar: nombre y rol, con la regla del último Administrador.
- Activar y desactivar: reglas, efecto sobre la sesión y el login (HU09).
- Listado: búsqueda, filtros y eficiencia.
"""

import re

import pytest
from django.core import mail
from django.test import Client

from auditoria.models import AccionAuditoria, EventoAuditoria
from usuarios import gestion
from usuarios.models import EstadoUsuario, Rol, Usuario

pytestmark = pytest.mark.django_db

CLAVE = "Zx9qLm2vTb"
NUEVA = "Acero2026Planta"
LISTA = "/usuarios/"
NUEVO = "/usuarios/nuevo/"


def crear(rol=Rol.OPERADOR, email=None, nombre=None):
    return Usuario.objects.create_user(
        email or f"{rol.lower()}@aza.cl", CLAVE,
        nombre_completo=nombre or f"Usuario {rol}", rol=Rol.objects.get(nombre=rol),
    )


def rol(nombre):
    return Rol.objects.get(nombre=nombre)


def inactivo():
    return EstadoUsuario.objects.get(nombre=EstadoUsuario.INACTIVO)


@pytest.fixture
def admin():
    return crear(Rol.ADMINISTRADOR, "admin@aza.cl", "Gustavo Quezada")


@pytest.fixture
def cliente_admin(client, admin):
    client.force_login(admin)
    return client


def token_del_correo():
    return re.search(r"/accounts/recuperar/([\w-]+)/", mail.outbox[-1].body).group(1)


# ---------- Permisos (CP-23) ----------

@pytest.mark.parametrize("nombre_rol, codigo", [
    (Rol.OPERADOR, 403),        # CP-23: «Operador accede a /usuarios/ sin ser Administrador → 403»
    (Rol.SUPERVISOR, 403),
    (Rol.ADMINISTRADOR, 200),
])
def test_solo_el_administrador_entra_a_la_gestion(client, nombre_rol, codigo):
    client.force_login(crear(nombre_rol))
    assert client.get(LISTA).status_code == codigo
    assert client.get(NUEVO).status_code == codigo


def test_un_operador_tampoco_puede_cambiar_estados_por_post(client):
    operador, otro = crear(Rol.OPERADOR), crear(Rol.OPERADOR, "otro@aza.cl")
    client.force_login(operador)
    assert client.post(f"/usuarios/{otro.pk}/estado/", {"activo": "0"}).status_code == 403
    otro.refresh_from_db()
    assert otro.is_active


def test_sin_sesion_se_pide_iniciar_sesion(client):
    respuesta = client.get(LISTA)
    assert respuesta.status_code == 302
    assert respuesta.url.startswith("/accounts/login/")


def test_cambiar_estado_y_enviar_enlace_solo_aceptan_post(cliente_admin):
    otro = crear()
    assert cliente_admin.get(f"/usuarios/{otro.pk}/estado/").status_code == 405
    assert cliente_admin.get(f"/usuarios/{otro.pk}/enlace/").status_code == 405


def test_un_usuario_inexistente_da_404(cliente_admin):
    assert cliente_admin.get("/usuarios/9999/editar/").status_code == 404


# ---------- Crear ----------

def test_crear_una_cuenta_activa_sin_contrasena_y_con_enlace(cliente_admin):
    respuesta = cliente_admin.post(NUEVO, {
        "nombre_completo": "Ana Pérez", "email": "ANA@aza.cl ", "rol": rol(Rol.SUPERVISOR).pk,
    })
    assert respuesta.status_code == 302
    assert respuesta.url == LISTA

    nueva = Usuario.objects.get(email="ana@aza.cl")       # correo normalizado
    assert nueva.rol.nombre == Rol.SUPERVISOR
    assert nueva.is_active
    assert not nueva.has_usable_password()                  # nadie conoce su contraseña

    correo = mail.outbox[-1]
    assert correo.to == ["ana@aza.cl"]
    assert "Se creó tu cuenta" in correo.body
    assert "Supervisor" in correo.body


def test_la_persona_define_su_contrasena_con_el_enlace_y_entra(client, cliente_admin):
    cliente_admin.post(NUEVO, {"nombre_completo": "Ana Pérez", "email": "ana@aza.cl", "rol": rol(Rol.OPERADOR).pk})
    url = f"/accounts/recuperar/{token_del_correo()}/"

    persona = Client()
    persona.post(url, {"new_password1": NUEVA, "new_password2": NUEVA})
    respuesta = persona.post("/accounts/login/", {"email": "ana@aza.cl", "password": NUEVA})
    assert respuesta.status_code == 302
    assert respuesta.url == "/"


def test_la_creacion_queda_en_la_auditoria_sin_contrasena(cliente_admin, admin):
    cliente_admin.post(NUEVO, {"nombre_completo": "Ana Pérez", "email": "ana@aza.cl", "rol": rol(Rol.OPERADOR).pk})
    evento = EventoAuditoria.objects.get(accion__nombre=AccionAuditoria.CREACION)
    nueva = Usuario.objects.get(email="ana@aza.cl")
    assert evento.usuario == admin
    assert (evento.entidad, evento.entidad_id) == ("usuario", nueva.pk)
    assert evento.valor_nuevo == {
        "nombre_completo": "Ana Pérez", "email": "ana@aza.cl", "rol": "Operador", "estado": "Activo",
    }


@pytest.mark.parametrize("email", ["operador@aza.cl", "OPERADOR@AZA.CL"])
def test_no_se_repite_un_correo_aunque_cambien_las_mayusculas(cliente_admin, email):
    crear(Rol.OPERADOR)
    respuesta = cliente_admin.post(NUEVO, {"nombre_completo": "Otra", "email": email, "rol": rol(Rol.OPERADOR).pk})
    assert respuesta.status_code == 200
    assert "Ya existe una cuenta con este correo" in respuesta.content.decode()
    assert Usuario.objects.filter(email="operador@aza.cl").count() == 1


def test_campos_obligatorios(cliente_admin):
    respuesta = cliente_admin.post(NUEVO, {"nombre_completo": "", "email": "no-es-correo", "rol": ""})
    assert respuesta.status_code == 200
    assert set(respuesta.context["formulario"].errors) == {"nombre_completo", "email", "rol"}
    assert mail.outbox == []


# ---------- Editar ----------

def test_editar_nombre_y_rol_queda_auditado_con_solo_los_cambios(cliente_admin, admin):
    ana = crear(Rol.OPERADOR, "ana@aza.cl", "Ana")
    respuesta = cliente_admin.post(f"/usuarios/{ana.pk}/editar/",
                                   {"nombre_completo": "Ana", "rol": rol(Rol.SUPERVISOR).pk})
    assert respuesta.status_code == 302

    ana.refresh_from_db()
    assert ana.rol.nombre == Rol.SUPERVISOR
    evento = EventoAuditoria.objects.get(accion__nombre=AccionAuditoria.MODIFICACION)
    assert evento.valor_previo == {"rol": "Operador"}
    assert evento.valor_nuevo == {"rol": "Supervisor"}


def test_guardar_sin_cambios_no_llena_la_bitacora(cliente_admin):
    ana = crear(Rol.OPERADOR, "ana@aza.cl", "Ana")
    cliente_admin.post(f"/usuarios/{ana.pk}/editar/", {"nombre_completo": "Ana", "rol": rol(Rol.OPERADOR).pk})
    assert not EventoAuditoria.objects.exists()


def test_el_formulario_de_edicion_viene_con_los_datos_actuales(cliente_admin):
    ana = crear(Rol.SUPERVISOR, "ana@aza.cl", "Ana Pérez")
    html = cliente_admin.get(f"/usuarios/{ana.pk}/editar/").content.decode()
    assert 'value="Ana Pérez"' in html
    assert "ana@aza.cl" in html  # se muestra, pero no es un campo editable
    assert 'name="email"' not in html


def test_no_se_quita_el_rol_al_ultimo_administrador(cliente_admin, admin):
    respuesta = cliente_admin.post(f"/usuarios/{admin.pk}/editar/",
                                   {"nombre_completo": admin.nombre_completo, "rol": rol(Rol.OPERADOR).pk})
    assert respuesta.status_code == 200
    assert "último Administrador activo" in respuesta.content.decode()
    admin.refresh_from_db()
    assert admin.rol.nombre == Rol.ADMINISTRADOR


def test_con_otro_administrador_activo_si_se_puede_cambiar_el_rol(admin):
    otro = crear(Rol.ADMINISTRADOR, "otro.admin@aza.cl")
    gestion.editar_usuario(otro, otro.nombre_completo, rol(Rol.SUPERVISOR), por=admin)
    otro.refresh_from_db()
    assert otro.rol.nombre == Rol.SUPERVISOR


# ---------- Activar y desactivar ----------

def test_desactivar_cierra_la_sesion_e_impide_el_login(cliente_admin, admin):
    """HU09: «Dado que desactivo un usuario, cuando este intenta iniciar sesión, el sistema le deniega el acceso»."""
    ana = crear(Rol.OPERADOR, "ana@aza.cl")
    navegador_de_ana = Client()
    navegador_de_ana.force_login(ana)
    assert navegador_de_ana.get("/").status_code == 200

    respuesta = cliente_admin.post(f"/usuarios/{ana.pk}/estado/", {"activo": "0"})
    assert respuesta.status_code == 302

    ana.refresh_from_db()
    assert not ana.is_active
    assert navegador_de_ana.get("/").status_code == 302                     # su sesión dejó de servir
    login = Client().post("/accounts/login/", {"email": "ana@aza.cl", "password": CLAVE})
    assert "Credenciales incorrectas" in login.content.decode()             # mensaje genérico

    evento = EventoAuditoria.objects.get()
    assert evento.accion.nombre == AccionAuditoria.DESACTIVACION
    assert (evento.valor_previo, evento.valor_nuevo) == ({"estado": "Activo"}, {"estado": "Inactivo"})


def test_activar_de_nuevo(cliente_admin):
    ana = crear(Rol.OPERADOR, "ana@aza.cl")
    ana.estado = inactivo()
    ana.save()
    cliente_admin.post(f"/usuarios/{ana.pk}/estado/", {"activo": "1"})
    ana.refresh_from_db()
    assert ana.is_active
    assert EventoAuditoria.objects.get().accion.nombre == AccionAuditoria.ACTIVACION


def test_nadie_puede_desactivarse_a_si_mismo(cliente_admin, admin):
    crear(Rol.ADMINISTRADOR, "otro.admin@aza.cl")  # aun habiendo otro Administrador
    respuesta = cliente_admin.post(f"/usuarios/{admin.pk}/estado/", {"activo": "0"}, follow=True)
    assert "No puedes desactivar tu propia cuenta" in respuesta.content.decode()
    admin.refresh_from_db()
    assert admin.is_active


def test_no_se_desactiva_al_ultimo_administrador_activo(admin):
    otro_admin = crear(Rol.ADMINISTRADOR, "otro.admin@aza.cl")
    gestion.cambiar_estado(otro_admin, False, por=admin)        # quedaba otro: se puede
    with pytest.raises(gestion.OperacionNoPermitida):
        # Un Supervisor no llega a esta vista, pero la regla vive en el servicio, no en la pantalla.
        gestion.cambiar_estado(admin, False, por=crear(Rol.SUPERVISOR))


def test_pedir_el_mismo_estado_no_hace_nada(admin):
    ana = crear(Rol.OPERADOR, "ana@aza.cl")
    gestion.cambiar_estado(ana, True, por=admin)
    assert not EventoAuditoria.objects.exists()


# ---------- Reenviar el enlace ----------

def test_reenviar_el_enlace_anula_el_anterior(cliente_admin):
    cliente_admin.post(NUEVO, {"nombre_completo": "Ana", "email": "ana@aza.cl", "rol": rol(Rol.OPERADOR).pk})
    primero = token_del_correo()
    ana = Usuario.objects.get(email="ana@aza.cl")

    cliente_admin.post(f"/usuarios/{ana.pk}/enlace/")
    segundo = token_del_correo()
    assert segundo != primero
    assert Client().get(f"/accounts/recuperar/{primero}/").status_code == 400
    assert Client().get(f"/accounts/recuperar/{segundo}/").status_code == 200


def test_no_se_envia_enlace_a_una_cuenta_inactiva(cliente_admin):
    ana = crear(Rol.OPERADOR, "ana@aza.cl")
    ana.estado = inactivo()
    ana.save()
    respuesta = cliente_admin.post(f"/usuarios/{ana.pk}/enlace/", follow=True)
    assert "La cuenta está inactiva" in respuesta.content.decode()
    assert mail.outbox == []


# ---------- Listado ----------

def test_buscar_por_nombre_o_correo_y_filtrar(cliente_admin):
    crear(Rol.OPERADOR, "ana.perez@aza.cl", "Ana Pérez")
    crear(Rol.SUPERVISOR, "bruno@aza.cl", "Bruno Soto")
    inactiva = crear(Rol.OPERADOR, "carla@aza.cl", "Carla Díaz")
    inactiva.estado = inactivo()
    inactiva.save()

    def cuantos(**filtros):
        return cliente_admin.get(LISTA, filtros).context["pagina"].paginator.count

    assert cuantos(q="pérez") == 1                 # por nombre, sin importar mayúsculas
    assert cuantos(q="bruno@") == 1                # por correo
    assert cuantos(rol=rol(Rol.OPERADOR).pk) == 2
    assert cuantos(estado=inactivo().pk) == 1
    assert cuantos() == 4                          # incluye al Administrador


def test_el_listado_marca_las_cuentas_sin_contrasena(cliente_admin):
    gestion_html = cliente_admin.post(NUEVO, {"nombre_completo": "Ana", "email": "ana@aza.cl",
                                              "rol": rol(Rol.OPERADOR).pk}, follow=True).content.decode()
    assert "Cuenta creada" in gestion_html
    assert "Sin contraseña" in gestion_html


def test_el_listado_no_hace_una_consulta_por_usuario(cliente_admin, django_assert_max_num_queries):
    for i in range(20):
        crear(Rol.OPERADOR, f"persona{i}@aza.cl")
    with django_assert_max_num_queries(10):
        cliente_admin.get(LISTA)
