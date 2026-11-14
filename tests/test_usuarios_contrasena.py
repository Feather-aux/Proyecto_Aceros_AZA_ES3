"""Pruebas de la política de contraseñas (ES2 §6.1).

Regla: mínimo 10 caracteres, con mayúscula, minúscula y número, y que no sea
una contraseña común ni parecida al correo o al nombre del usuario.

Se prueba con validate_password(), la misma función que usarán el cambio de
contraseña, la recuperación (CU-02) y la gestión de usuarios (CU-11).
No necesitan base de datos: el usuario de prueba nunca se guarda.
"""

import pytest
from django.contrib.auth.password_validation import (
    get_default_password_validators,
    password_validators_help_texts,
    validate_password,
)
from django.core.exceptions import ValidationError

from usuarios.models import Usuario
from usuarios.validadores import ComplejidadContrasenaValidator


def codigos_de_error(password, user=None):
    """Devuelve la lista de códigos de error de una contraseña ([] si es válida)."""
    try:
        validate_password(password, user)
    except ValidationError as error:
        return [e.code for e in error.error_list]
    return []


# ---------- Contraseñas válidas ----------

@pytest.mark.parametrize("password", [
    "Zx9qLm2vTb",        # exactamente 10 caracteres: el límite
    "Acero2026Planta",   # más larga
    "Ñandú-Sur7Frío",    # con tildes, ñ y símbolos
])
def test_contrasenas_validas_se_aceptan(password):
    assert codigos_de_error(password) == []


# ---------- Largo mínimo ----------

def test_nueve_caracteres_es_muy_corta():
    assert "password_too_short" in codigos_de_error("Abcdefgh1")


def test_diez_caracteres_es_suficiente():
    assert "password_too_short" not in codigos_de_error("Abcdefghi1")


# ---------- Complejidad ----------

@pytest.mark.parametrize("password, codigo", [
    ("zx9qlm2vtbk", "sin_mayuscula"),
    ("ZX9QLM2VTBK", "sin_minuscula"),
    ("ZxQqLmWvTbK", "sin_numero"),
])
def test_falta_un_tipo_de_caracter(password, codigo):
    assert codigos_de_error(password) == [codigo]


def test_informa_todos_los_requisitos_que_faltan_a_la_vez():
    """Quien escribe 'aaaaaaaaaaaa' debe ver todo lo que falta, no corregir de a uno."""
    codigos = codigos_de_error("aaaaaaaaaaaa")
    assert set(codigos) == {"sin_mayuscula", "sin_numero"}


# ---------- Validadores de Django ----------

def test_contrasena_comun_es_rechazada():
    # Cumple largo y complejidad, pero está en la lista de contraseñas comunes.
    assert "password_too_common" in codigos_de_error("Password123")


def test_contrasena_parecida_al_correo_es_rechazada():
    usuario = Usuario(email="ana.perez@aza.cl", nombre_completo="Ana Pérez")
    # Es el correo con un número al final: casi una copia.
    assert "password_too_similar" in codigos_de_error("Ana.Perez@aza.cl1", usuario)


def test_contrasena_parecida_al_nombre_es_rechazada():
    usuario = Usuario(email="x@aza.cl", nombre_completo="Gustavo Quezada")
    assert "password_too_similar" in codigos_de_error("Gustavo-Quezada1", usuario)


# ---------- Configuración ----------

def test_el_validador_propio_esta_en_settings():
    clases = [type(v) for v in get_default_password_validators()]
    assert ComplejidadContrasenaValidator in clases


def test_los_textos_de_ayuda_incluyen_las_reglas():
    ayuda = " ".join(password_validators_help_texts())
    assert "10 caracteres" in ayuda
    assert "mayúscula" in ayuda
