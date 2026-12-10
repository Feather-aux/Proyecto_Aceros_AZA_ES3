"""Pruebas del token de ingesta (RF-06 · D-08 · base de CP-05 y CP-08).

Los estados Activo y Revocado los carga la migración 0004_datos_token_ingesta,
que pytest-django ejecuta al crear la base de datos de prueba.
"""

from datetime import UTC, datetime

import pytest
from django.db import IntegrityError, transaction

from inspecciones.models import EstadoTokenIngesta, TokenIngesta
from inspecciones.servicios_tokens import crear_token, hash_token, revocar_token

pytestmark = pytest.mark.django_db

AHORA = datetime(2026, 11, 14, 12, 0, tzinfo=UTC)


def test_el_catalogo_inicial_coincide_con_las_constantes():
    """La migración de datos y las constantes del modelo deben decir lo mismo."""
    estados = set(EstadoTokenIngesta.objects.values_list("nombre", flat=True))

    assert estados == {EstadoTokenIngesta.ACTIVO, EstadoTokenIngesta.REVOCADO}


def test_un_token_nuevo_queda_activo():
    registro, _token = crear_token("Simulador planta")

    assert registro.estado.nombre == EstadoTokenIngesta.ACTIVO
    assert registro.activo
    assert registro.revocado_en is None


def test_en_la_base_se_guarda_el_hash_y_no_el_token():
    """Si alguien lee la base de datos, no obtiene un token utilizable."""
    registro, token = crear_token("Simulador planta")
    registro.refresh_from_db()

    assert registro.hash_token == hash_token(token)
    assert registro.hash_token != token
    assert len(registro.hash_token) == 64
    assert not TokenIngesta.objects.filter(hash_token=token).exists()


def test_cada_token_es_distinto():
    _r1, token1 = crear_token("Simulador A")
    _r2, token2 = crear_token("Simulador B")

    assert token1 != token2


def test_un_token_nunca_empieza_con_guion(monkeypatch):
    """Con «--token -Abc…» el simulador fallaba: la terminal toma el token por otra opción.

    Pasaba al azar en el CI (1 de cada 64 tokens). Se fuerza el caso: el primer token sale con guion
    y crear_token debe descartarlo y entregar el siguiente.
    """
    candidatos = iter(["-empieza-con-guion", "valido-sin-guion-al-inicio"])
    monkeypatch.setattr("inspecciones.servicios_tokens.secrets.token_urlsafe", lambda _n: next(candidatos))

    _registro, token = crear_token("Simulador planta")

    assert token == "valido-sin-guion-al-inicio"


def test_los_tokens_reales_tampoco_empiezan_con_guion():
    """Sin trucos: 200 tokens reales (con 1 de 64 con guion, el viejo código fallaba aquí casi siempre)."""
    tokens = [crear_token(f"Cliente {i}")[1] for i in range(200)]

    assert not any(token.startswith("-") for token in tokens)
    assert len(set(tokens)) == 200


def test_el_simulador_acepta_cualquier_token_generado(tmp_path):
    """El simulador recibe el token por --token sin que argparse lo confunda con una opción."""
    from simulador.__main__ import crear_parser

    _registro, token = crear_token("Simulador planta")
    args = crear_parser().parse_args(["--token", token, "--cola", str(tmp_path / "cola.sqlite3")])

    assert args.token == token


def test_no_se_puede_repetir_el_hash():
    registro, _token = crear_token("Simulador planta")

    with pytest.raises(IntegrityError), transaction.atomic():
        TokenIngesta.objects.create(nombre_cliente="Copia", hash_token=registro.hash_token)


def test_el_nombre_del_cliente_se_normaliza():
    registro, _token = crear_token("  Simulador    planta  ")

    assert registro.nombre_cliente == "Simulador planta"


def test_revocar_deja_el_token_inactivo_y_guarda_la_fecha():
    registro, _token = crear_token("Simulador planta")

    revocar_token(registro, ahora=AHORA)
    registro.refresh_from_db()

    assert registro.estado.nombre == EstadoTokenIngesta.REVOCADO
    assert not registro.activo
    assert registro.revocado_en == AHORA


def test_revocar_dos_veces_conserva_la_primera_fecha():
    registro, _token = crear_token("Simulador planta")
    revocar_token(registro, ahora=AHORA)

    revocar_token(registro, ahora=datetime(2026, 12, 1, tzinfo=UTC))
    registro.refresh_from_db()

    assert registro.revocado_en == AHORA


def test_un_token_no_se_puede_borrar():
    """D-08: el token se conserva para saber qué inspecciones envió."""
    registro, _token = crear_token("Simulador planta")

    with pytest.raises(PermissionError):
        registro.delete()

    assert TokenIngesta.objects.filter(pk=registro.pk).exists()


def test_no_se_puede_borrar_un_estado_en_uso():
    """PROTECT: el estado Activo no se puede borrar mientras un token lo use."""
    from django.db.models import ProtectedError

    crear_token("Simulador planta")

    with pytest.raises(ProtectedError):
        EstadoTokenIngesta.objects.get(nombre=EstadoTokenIngesta.ACTIVO).delete()
