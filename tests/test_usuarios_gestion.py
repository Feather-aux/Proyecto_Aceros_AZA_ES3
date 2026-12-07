"""Pruebas de la gestión de usuarios por el Administrador (CU-11 · RF-05 · HU09 · CP-23).

Grupos:
- Permisos: solo el Administrador entra y las acciones de cambio exigen POST.
- Crear: cuenta activa con la contraseña inicial que define el Administrador (SC-01) y auditoría.
- Cambiar contraseña: el Administrador la fija directamente (SC-01).
- Editar: nombre y rol, con la regla del último Administrador.
- Activar y desactivar: reglas, efecto sobre la sesión y el login (HU09).
- Listado: búsqueda, filtros y eficiencia.
"""

from datetime import timedelta

import pytest
from django.core import mail
from django.test import Client
from django.utils import timezone

from auditoria.models import AccionAuditoria, EventoAuditoria
from usuarios import gestion, recuperacion
from usuarios.models import EstadoUsuario, Rol, TokenRecuperacion, Usuario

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


def datos_nuevo(**cambios):
    """POST válido para crear una cuenta; `cambios` reemplaza campos."""
    datos = {"nombre_completo": "Ana Pérez", "email": "ana@aza.cl", "rol": rol(Rol.OPERADOR).pk,
             "password1": NUEVA, "password2": NUEVA}
    datos.update(cambios)
    return datos


def url_contrasena(usuario):
    return f"/usuarios/{usuario.pk}/contrasena/"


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


def test_cambiar_estado_solo_acepta_post(cliente_admin):
    otro = crear()
    assert cliente_admin.get(f"/usuarios/{otro.pk}/estado/").status_code == 405


def test_el_enlace_de_bienvenida_ya_no_existe(cliente_admin):
    """SC-01: el Administrador define la contraseña; ya no hay «Enviar enlace» en la gestión."""
    otro = crear()
    assert cliente_admin.post(f"/usuarios/{otro.pk}/enlace/").status_code == 404


def test_un_usuario_inexistente_da_404(cliente_admin):
    assert cliente_admin.get("/usuarios/9999/editar/").status_code == 404


# ---------- Crear ----------

def test_crear_una_cuenta_activa_con_la_contrasena_del_administrador(cliente_admin):
    respuesta = cliente_admin.post(NUEVO, datos_nuevo(email="ANA@aza.cl ", rol=rol(Rol.SUPERVISOR).pk))
    assert respuesta.status_code == 302
    assert respuesta.url == LISTA

    nueva = Usuario.objects.get(email="ana@aza.cl")       # correo normalizado
    assert nueva.rol.nombre == Rol.SUPERVISOR
    assert nueva.is_active
    assert nueva.check_password(NUEVA)
    assert nueva.password != NUEVA                          # se guarda el hash, nunca la clave
    assert mail.outbox == []                                # ya no se envía enlace de bienvenida


def test_la_persona_entra_con_la_contrasena_inicial(cliente_admin):
    cliente_admin.post(NUEVO, datos_nuevo())
    respuesta = Client().post("/accounts/login/", {"email": "ana@aza.cl", "password": NUEVA})
    assert respuesta.status_code == 302
    assert respuesta.url == "/monitoreo/"  # es Operador: entra directo al monitoreo


def test_la_creacion_queda_en_la_auditoria_sin_contrasena(cliente_admin, admin):
    cliente_admin.post(NUEVO, datos_nuevo())
    evento = EventoAuditoria.objects.get(accion__nombre=AccionAuditoria.CREACION)
    nueva = Usuario.objects.get(email="ana@aza.cl")
    assert evento.usuario == admin
    assert (evento.entidad, evento.entidad_id) == ("usuario", nueva.pk)
    assert evento.valor_nuevo == {
        "nombre_completo": "Ana Pérez", "email": "ana@aza.cl", "rol": "Operador", "estado": "Activo",
    }
    assert NUEVA not in str(evento.valor_nuevo) and nueva.password not in str(evento.valor_nuevo)


@pytest.mark.parametrize("clave, repeticion, campo, texto", [
    ("Acero2026Planta", "Acero2026Plantx", "password2", "no coinciden"),
    ("corta1A", "corta1A", "password1", "demasiado corta"),
    ("aceroplanta2026", "aceroplanta2026", "password1", "mayúscula"),
    ("AnaPerez2026", "AnaPerez2026", "password1", "similar"),       # parecida al nombre de la persona
])
def test_la_contrasena_inicial_cumple_la_politica(cliente_admin, clave, repeticion, campo, texto):
    respuesta = cliente_admin.post(NUEVO, datos_nuevo(nombre_completo="Ana Perez", password1=clave,
                                                      password2=repeticion))
    assert respuesta.status_code == 200
    errores = respuesta.context["formulario"].errors
    assert campo in errores
    assert texto in " ".join(errores[campo])
    assert not Usuario.objects.filter(email="ana@aza.cl").exists()


@pytest.mark.parametrize("email", ["operador@aza.cl", "OPERADOR@AZA.CL"])
def test_no_se_repite_un_correo_aunque_cambien_las_mayusculas(cliente_admin, email):
    crear(Rol.OPERADOR)
    respuesta = cliente_admin.post(NUEVO, datos_nuevo(nombre_completo="Otra", email=email))
    assert respuesta.status_code == 200
    assert "Ya existe una cuenta con este correo" in respuesta.content.decode()
    assert Usuario.objects.filter(email="operador@aza.cl").count() == 1


def test_campos_obligatorios(cliente_admin):
    respuesta = cliente_admin.post(NUEVO, {"nombre_completo": "", "email": "no-es-correo", "rol": ""})
    assert respuesta.status_code == 200
    assert set(respuesta.context["formulario"].errors) == {"nombre_completo", "email", "rol", "password1", "password2"}
    assert not Usuario.objects.filter(email="no-es-correo").exists()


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


# ---------- Cambiar contraseña (SC-01) ----------

@pytest.mark.parametrize("nombre_rol, codigo", [(Rol.OPERADOR, 403), (Rol.SUPERVISOR, 403)])
def test_solo_el_administrador_cambia_contrasenas(client, nombre_rol, codigo):
    victima = crear(Rol.OPERADOR, "victima@aza.cl")
    client.force_login(crear(nombre_rol, f"{nombre_rol.lower()}.2@aza.cl"))
    assert client.get(url_contrasena(victima)).status_code == codigo
    assert client.post(url_contrasena(victima), {"password1": NUEVA, "password2": NUEVA}).status_code == codigo
    victima.refresh_from_db()
    assert victima.check_password(CLAVE)


@pytest.mark.parametrize("nombre_rol", [Rol.OPERADOR, Rol.SUPERVISOR, Rol.ADMINISTRADOR])
def test_el_administrador_cambia_la_contrasena_de_cualquier_rol(cliente_admin, admin, nombre_rol):
    persona = crear(nombre_rol, f"{nombre_rol.lower()}.x@aza.cl")
    respuesta = cliente_admin.post(url_contrasena(persona), {"password1": NUEVA, "password2": NUEVA}, follow=True)
    assert "Se actualizó la contraseña" in respuesta.content.decode()
    persona.refresh_from_db()
    assert persona.check_password(NUEVA)
    assert not persona.check_password(CLAVE)

    evento = EventoAuditoria.objects.get()
    assert (evento.usuario, evento.accion.nombre) == (admin, AccionAuditoria.MODIFICACION)
    assert (evento.entidad, evento.entidad_id) == ("usuario", persona.pk)
    assert evento.valor_nuevo == {"contraseña": "asignada por el Administrador"}
    assert NUEVA not in str(evento.valor_previo) + str(evento.valor_nuevo)


def test_cambiar_la_contrasena_cierra_las_sesiones_de_la_persona(cliente_admin):
    ana = crear(Rol.OPERADOR, "ana@aza.cl")
    navegador_de_ana = Client()
    navegador_de_ana.force_login(ana)
    assert navegador_de_ana.get("/").status_code == 200

    cliente_admin.post(url_contrasena(ana), {"password1": NUEVA, "password2": NUEVA})
    assert navegador_de_ana.get("/").status_code == 302              # su sesión anterior ya no sirve
    assert Client().login(email="ana@aza.cl", password=NUEVA)         # con la clave nueva sí entra


def test_la_propia_contrasena_no_se_cambia_desde_la_gestion(cliente_admin, admin):
    """Para su propia cuenta, el Administrador va a «Cambiar mi contraseña», que pide la actual."""
    respuesta = cliente_admin.post(url_contrasena(admin), {"password1": NUEVA, "password2": NUEVA})
    assert respuesta.status_code == 302
    assert respuesta.url == "/accounts/cambiar-contrasena/"
    admin.refresh_from_db()
    assert admin.check_password(CLAVE)  # no cambió


def test_cambiar_la_contrasena_levanta_el_bloqueo_y_anula_enlaces(cliente_admin, admin):
    ana = crear(Rol.OPERADOR, "ana@aza.cl")
    token = recuperacion.crear_token(ana)
    ana.intentos_fallidos = 5
    ana.bloqueado_hasta = timezone.now() + timedelta(minutes=15)
    ana.save()

    cliente_admin.post(url_contrasena(ana), {"password1": NUEVA, "password2": NUEVA})
    ana.refresh_from_db()
    assert (ana.intentos_fallidos, ana.bloqueado_hasta) == (0, None)
    assert recuperacion.buscar_token_valido(token) is None             # el enlace pendiente ya no sirve
    assert TokenRecuperacion.objects.filter(usuario=ana).count() == 1   # se anula, no se borra


@pytest.mark.parametrize("clave, repeticion, campo", [
    ("Acero2026Planta", "Otra2026Planta", "password2"),
    ("corta", "corta", "password1"),
    ("operador2026A", "operador2026A", "password1"),   # parecida al correo de la persona
])
def test_la_contrasena_nueva_cumple_la_politica(cliente_admin, clave, repeticion, campo):
    ana = crear(Rol.OPERADOR, "operador@aza.cl")
    respuesta = cliente_admin.post(url_contrasena(ana), {"password1": clave, "password2": repeticion})
    assert respuesta.status_code == 200
    assert campo in respuesta.context["formulario"].errors
    ana.refresh_from_db()
    assert ana.check_password(CLAVE)
    assert not EventoAuditoria.objects.exists()


def test_cambiar_contrasena_de_un_usuario_inexistente_da_404(cliente_admin):
    assert cliente_admin.get("/usuarios/9999/contrasena/").status_code == 404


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
    """Las cuentas creadas antes de SC-01 pueden no tener contraseña: el listado lo avisa."""
    Usuario.objects.create_user("antigua@aza.cl", None, nombre_completo="Cuenta antigua")
    html = cliente_admin.get(LISTA).content.decode()
    assert "Sin contraseña" in html


def test_el_listado_pide_confirmar_antes_de_desactivar_o_activar(cliente_admin):
    ana = crear(Rol.OPERADOR, "ana@aza.cl")
    html = cliente_admin.get(LISTA).content.decode()
    assert "¿Desactivar la cuenta ana@aza.cl?" in html
    assert f'href="/usuarios/{ana.pk}/contrasena/"' in html
    ana.estado = inactivo()
    ana.save()
    assert "¿Activar la cuenta ana@aza.cl?" in cliente_admin.get(LISTA).content.decode()


def test_el_listado_no_hace_una_consulta_por_usuario(cliente_admin, django_assert_max_num_queries):
    for i in range(20):
        crear(Rol.OPERADOR, f"persona{i}@aza.cl")
    with django_assert_max_num_queries(10):
        cliente_admin.get(LISTA)
