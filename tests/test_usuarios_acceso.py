"""Pruebas de la política de acceso: credenciales y bloqueo por intentos fallidos.

Cubre: CU-01 (flujos alternativos 1 y 2) · RF-01 · RNF-01 · HU01 · CP-02 y CP-03.
El paso del tiempo se simula pasando `ahora` a `autenticar()`: así no hay que esperar 15 minutos.
"""

from datetime import UTC, datetime, timedelta

import pytest
from django.conf import settings

from usuarios.models import EstadoUsuario, Usuario
from usuarios.servicios import autenticar

pytestmark = pytest.mark.django_db

CLAVE = "Zx9qLm2vTb"
EMAIL = "ana@aza.cl"
AHORA = datetime(2026, 11, 3, 12, 0, tzinfo=UTC)  # instante fijo: pruebas predecibles

# La política global parte con los valores del entorno (por defecto 5 intentos y 15 minutos).
# Los cambios del Administrador y las excepciones por cuenta se prueban en test_politica_acceso.py.
MAX_INTENTOS_FALLIDOS = settings.ACCESO_MAX_INTENTOS
MINUTOS_BLOQUEO = settings.ACCESO_MINUTOS_BLOQUEO


def crear_usuario(**extra):
    return Usuario.objects.create_user(EMAIL, CLAVE, nombre_completo="Ana Pérez", **extra)


def fallar(veces, ahora=AHORA):
    """Ayudante: realiza `veces` intentos con contraseña incorrecta y devuelve el último resultado."""
    resultado = None
    for _ in range(veces):
        resultado = autenticar(EMAIL, "incorrecta", ahora=ahora)
    return resultado


# ---------- Credenciales (CP-02) ----------

def test_credenciales_correctas_inician_sesion():
    crear_usuario()

    resultado = autenticar(EMAIL, CLAVE, ahora=AHORA)

    assert resultado.exitoso
    assert resultado.usuario.email == EMAIL
    assert resultado.bloqueado is False


def test_contrasena_incorrecta_se_rechaza_y_se_cuenta():
    usuario = crear_usuario()

    resultado = autenticar(EMAIL, "incorrecta", ahora=AHORA)
    usuario.refresh_from_db()

    assert not resultado.exitoso
    assert resultado.bloqueado is False
    assert usuario.intentos_fallidos == 1


def test_email_inexistente_responde_igual_que_contrasena_incorrecta():
    """Anti-enumeración: quien consulta no puede saber si la cuenta existe."""
    crear_usuario()

    inexistente = autenticar("no-existe@aza.cl", CLAVE, ahora=AHORA)
    mala_clave = autenticar(EMAIL, "incorrecta", ahora=AHORA)

    assert inexistente == mala_clave


def test_el_email_se_normaliza_al_autenticar():
    crear_usuario()

    assert autenticar("  ANA@aza.cl ", CLAVE, ahora=AHORA).exitoso


def test_usuario_inactivo_no_inicia_sesion_aunque_la_clave_sea_correcta():
    inactivo = EstadoUsuario.objects.get(nombre=EstadoUsuario.INACTIVO)
    crear_usuario(estado=inactivo)

    resultado = autenticar(EMAIL, CLAVE, ahora=AHORA)

    assert not resultado.exitoso
    assert resultado.bloqueado is False  # mismo mensaje genérico: no revela el estado


# ---------- Bloqueo por intentos fallidos (CP-03) ----------

def test_cuatro_fallos_no_bloquean_la_cuenta():
    usuario = crear_usuario()

    resultado = fallar(MAX_INTENTOS_FALLIDOS - 1)
    usuario.refresh_from_db()

    assert resultado.bloqueado is False
    assert usuario.bloqueado_hasta is None


def test_el_quinto_fallo_bloquea_la_cuenta_por_15_minutos():
    usuario = crear_usuario()

    resultado = fallar(MAX_INTENTOS_FALLIDOS)
    usuario.refresh_from_db()

    assert resultado.bloqueado is True
    assert resultado.minutos_restantes == MINUTOS_BLOQUEO
    assert usuario.bloqueado_hasta == AHORA + timedelta(minutes=MINUTOS_BLOQUEO)


def test_con_la_cuenta_bloqueada_falla_incluso_la_contrasena_correcta():
    crear_usuario()
    fallar(MAX_INTENTOS_FALLIDOS)

    resultado = autenticar(EMAIL, CLAVE, ahora=AHORA + timedelta(minutes=1))

    assert not resultado.exitoso
    assert resultado.bloqueado is True
    assert resultado.minutos_restantes == MINUTOS_BLOQUEO - 1


def test_los_intentos_durante_el_bloqueo_no_extienden_el_bloqueo():
    usuario = crear_usuario()
    fallar(MAX_INTENTOS_FALLIDOS)
    bloqueo_original = Usuario.objects.get(pk=usuario.pk).bloqueado_hasta

    fallar(3, ahora=AHORA + timedelta(minutes=5))

    assert Usuario.objects.get(pk=usuario.pk).bloqueado_hasta == bloqueo_original


def test_los_minutos_restantes_se_redondean_hacia_arriba():
    crear_usuario()
    fallar(MAX_INTENTOS_FALLIDOS)

    resultado = autenticar(EMAIL, CLAVE, ahora=AHORA + timedelta(minutes=14, seconds=1))

    assert resultado.minutos_restantes == 1


# ---------- Fin del bloqueo ----------

def test_un_segundo_antes_de_cumplirse_el_bloqueo_sigue_activo():
    crear_usuario()
    fallar(MAX_INTENTOS_FALLIDOS)

    resultado = autenticar(EMAIL, CLAVE, ahora=AHORA + timedelta(minutes=15) - timedelta(seconds=1))

    assert resultado.bloqueado is True


def test_al_cumplirse_los_15_minutos_se_puede_entrar_y_se_limpia_el_contador():
    usuario = crear_usuario()
    fallar(MAX_INTENTOS_FALLIDOS)

    resultado = autenticar(EMAIL, CLAVE, ahora=AHORA + timedelta(minutes=15))
    usuario.refresh_from_db()

    assert resultado.exitoso
    assert usuario.intentos_fallidos == 0
    assert usuario.bloqueado_hasta is None


def test_tras_vencer_el_bloqueo_un_fallo_empieza_a_contar_desde_uno():
    usuario = crear_usuario()
    fallar(MAX_INTENTOS_FALLIDOS)

    resultado = fallar(1, ahora=AHORA + timedelta(minutes=16))
    usuario.refresh_from_db()

    assert resultado.bloqueado is False
    assert usuario.intentos_fallidos == 1
    assert usuario.bloqueado_hasta is None


# ---------- Intentos "consecutivos" ----------

def test_un_acceso_correcto_reinicia_el_conteo_de_fallos():
    usuario = crear_usuario()
    fallar(MAX_INTENTOS_FALLIDOS - 1)

    assert autenticar(EMAIL, CLAVE, ahora=AHORA).exitoso
    resultado = fallar(MAX_INTENTOS_FALLIDOS - 1)
    usuario.refresh_from_db()

    assert resultado.bloqueado is False
    assert usuario.intentos_fallidos == MAX_INTENTOS_FALLIDOS - 1
