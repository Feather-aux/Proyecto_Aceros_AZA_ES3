"""Pruebas de los modelos del módulo usuarios.

Cubre: RF-01, RF-04, RF-05 (base de datos) y RNF-01.
Los catálogos (roles y estados) los carga la migración 0002_datos_iniciales,
que pytest-django ejecuta al crear la base de datos de prueba.
"""

import pytest
from django.contrib.auth import authenticate
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.utils import timezone

from usuarios.models import EstadoUsuario, Rol, TokenRecuperacion, Usuario

# Todas las pruebas de este archivo usan la base de datos de prueba.
pytestmark = pytest.mark.django_db

CLAVE = "Zx9qLm2vTb"  # cumple la política de ES2: 10+ caracteres, mayúscula, minúscula y dígito


def crear_usuario(email="ana@aza.cl", **extra):
    """Ayudante: crea un usuario con datos válidos para no repetir código."""
    return Usuario.objects.create_user(email, CLAVE, nombre_completo="Ana Pérez", **extra)


# ---------- Catálogos ----------

def test_los_catalogos_iniciales_coinciden_con_las_constantes():
    """La migración de datos y las constantes del modelo deben decir lo mismo."""
    roles = set(Rol.objects.values_list("nombre", flat=True))
    estados = set(EstadoUsuario.objects.values_list("nombre", flat=True))

    assert roles == {Rol.OPERADOR, Rol.SUPERVISOR, Rol.ADMINISTRADOR}
    assert estados == {EstadoUsuario.ACTIVO, EstadoUsuario.INACTIVO}


def test_no_se_puede_repetir_el_nombre_de_un_rol():
    with pytest.raises(IntegrityError), transaction.atomic():
        Rol.objects.create(nombre=Rol.OPERADOR)


def test_no_se_puede_borrar_un_rol_que_esta_en_uso():
    crear_usuario()

    with pytest.raises(ProtectedError):
        Rol.objects.get(nombre=Rol.OPERADOR).delete()


def test_no_se_puede_borrar_un_estado_que_esta_en_uso():
    crear_usuario()

    with pytest.raises(ProtectedError):
        EstadoUsuario.objects.get(nombre=EstadoUsuario.ACTIVO).delete()


# ---------- Creación de usuarios ----------

def test_crear_usuario_aplica_valores_por_defecto():
    usuario = crear_usuario()

    assert usuario.rol.nombre == Rol.OPERADOR  # mínimo privilegio
    assert usuario.estado.nombre == EstadoUsuario.ACTIVO
    assert usuario.is_active is True
    assert usuario.intentos_fallidos == 0
    assert usuario.bloqueado_hasta is None


def test_se_puede_indicar_otro_rol_al_crear():
    supervisor = Rol.objects.get(nombre=Rol.SUPERVISOR)

    usuario = crear_usuario(rol=supervisor)

    assert usuario.rol.nombre == Rol.SUPERVISOR


def test_crear_superusuario_es_administrador():
    usuario = Usuario.objects.create_superuser("root@aza.cl", CLAVE, nombre_completo="Root")

    assert usuario.rol.nombre == Rol.ADMINISTRADOR
    assert usuario.is_active is True


@pytest.mark.parametrize("email", ["", "   "])
def test_el_email_es_obligatorio(email):
    with pytest.raises(ValueError, match="email"):
        Usuario.objects.create_user(email, CLAVE, nombre_completo="Sin email")


# ---------- Contraseña (RNF-01) ----------

def test_la_contrasena_se_guarda_con_hash_y_nunca_en_texto_plano():
    usuario = crear_usuario()

    assert usuario.password != CLAVE
    assert usuario.password.startswith("pbkdf2_sha256$")
    assert usuario.check_password(CLAVE) is True
    assert usuario.check_password("otra-clave") is False


# ---------- Email normalizado ----------

def test_el_email_se_guarda_en_minusculas_y_sin_espacios():
    usuario = crear_usuario("  Ana@AZA.cl ")

    assert usuario.email == "ana@aza.cl"


def test_no_se_puede_repetir_un_email_aunque_cambien_las_mayusculas():
    crear_usuario("ana@aza.cl")

    with pytest.raises(IntegrityError), transaction.atomic():
        crear_usuario("ANA@aza.cl")


# ---------- Inicio de sesión ----------

def test_el_login_no_distingue_mayusculas_en_el_email():
    crear_usuario("ana@aza.cl")

    assert authenticate(email="ANA@aza.cl", password=CLAVE) is not None


def test_el_login_falla_con_contrasena_incorrecta():
    crear_usuario("ana@aza.cl")

    assert authenticate(email="ana@aza.cl", password="incorrecta") is None


def test_un_usuario_inactivo_no_puede_iniciar_sesion():
    inactivo = EstadoUsuario.objects.get(nombre=EstadoUsuario.INACTIVO)
    usuario = crear_usuario("ana@aza.cl", estado=inactivo)

    assert usuario.is_active is False
    assert authenticate(email="ana@aza.cl", password=CLAVE) is None


def test_desactivar_una_cuenta_cambia_su_estado():
    usuario = crear_usuario()

    usuario.estado = EstadoUsuario.objects.get(nombre=EstadoUsuario.INACTIVO)
    usuario.save()

    assert Usuario.objects.get(pk=usuario.pk).is_active is False


# ---------- Eficiencia ----------

def test_leer_rol_y_estado_no_hace_consultas_extra(django_assert_num_queries):
    crear_usuario()

    usuario = Usuario.objects.get(email="ana@aza.cl")  # 1 consulta, con JOIN

    with django_assert_num_queries(0):
        assert (usuario.rol.nombre, usuario.estado.nombre) == ("Operador", "Activo")


# ---------- Token de recuperación ----------

def test_borrar_un_usuario_borra_sus_tokens():
    usuario = crear_usuario()
    TokenRecuperacion.objects.create(usuario=usuario, hash_token="a" * 64, expira_en=timezone.now())

    usuario.delete()

    assert TokenRecuperacion.objects.count() == 0


def test_el_hash_del_token_es_unico():
    usuario = crear_usuario()
    TokenRecuperacion.objects.create(usuario=usuario, hash_token="a" * 64, expira_en=timezone.now())

    with pytest.raises(IntegrityError), transaction.atomic():
        TokenRecuperacion.objects.create(usuario=usuario, hash_token="a" * 64, expira_en=timezone.now())


def test_un_token_nuevo_no_esta_usado():
    usuario = crear_usuario()

    token = TokenRecuperacion.objects.create(usuario=usuario, hash_token="b" * 64, expira_en=timezone.now())

    assert token.usado_en is None


# ---------- Correspondencia con el DER físico ----------

@pytest.mark.parametrize(
    ("modelo", "campo", "columna"),
    [
        (Usuario, "password", "hash_password"),
        (Usuario, "last_login", "ultimo_acceso"),
        (Usuario, "rol", "rol_id"),
        (Usuario, "estado", "estado_id"),
        (TokenRecuperacion, "usuario", "usuario_id"),
    ],
)
def test_las_columnas_tiene_los_nombres_esperados(modelo, campo, columna):
    assert modelo._meta.get_field(campo).column == columna


@pytest.mark.parametrize(
    ("modelo", "tabla"),
    [
        (Rol, "rol"),
        (EstadoUsuario, "estado_usuario"),
        (Usuario, "usuario"),
        (TokenRecuperacion, "token_recuperacion"),
    ],
)
def test_las_tablas_se_llaman_como_en_el_der(modelo, tabla):
    assert modelo._meta.db_table == tabla
