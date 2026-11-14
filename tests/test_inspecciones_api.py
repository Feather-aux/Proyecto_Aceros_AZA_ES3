"""Pruebas de la API de ingesta POST /api/v1/inspecciones (CU-13).

Cubre: CP-05 (201) · CP-06 (400 con el campo) · CP-07 (401 token inválido) · CP-08 (409 duplicado)
· RF-06 · RF-07 · RN-05 · RN-06 · D-08.
Se usa APIClient de DRF: simula al sistema de captura enviando JSON por HTTP.
"""

from decimal import Decimal

import pytest
from django.core.management import call_command
from rest_framework.test import APIClient

from alertas.models import SeveridadAlerta
from inspecciones.models import EstadoInspeccion, Inspeccion
from inspecciones.servicios_tokens import crear_token, revocar_token
from produccion.models import EstadoLote, Lote
from recetas.models import Receta
from usuarios.models import Rol, Usuario

pytestmark = pytest.mark.django_db

URL = "/api/v1/inspecciones"


@pytest.fixture
def lote():
    receta = Receta.objects.create(codigo="R-06", espesor_mm=Decimal(6), materialidad="SAE 1008",
                                   limite_min=Decimal(170), limite_max=Decimal(190))
    return Lote.objects.create(codigo="L-001", receta=receta)


@pytest.fixture
def token():
    _registro, secreto = crear_token("Simulador planta")
    return secreto


@pytest.fixture
def cliente(token):
    api = APIClient()
    api.credentials(HTTP_AUTHORIZATION=f"Token {token}")
    return api


def cuerpo(**cambios):
    datos = {
        "idExterno": "I-1",
        "codigoLote": "L-001",
        "codigoBatch": "B-0001",
        "anguloGrados": 180.5,
        "timestampCaptura": "2026-11-14T15:00:00-03:00",
        "estadoOrigen": "OK",
    }
    datos.update(cambios)
    return {k: v for k, v in datos.items() if v is not None}


def enviar(cliente, **cambios):
    return cliente.post(URL, cuerpo(**cambios), format="json")


# ---------- 201 Created (CP-05) ----------

def test_una_inspeccion_valida_responde_201(cliente, lote):
    respuesta = enviar(cliente)

    assert respuesta.status_code == 201
    datos = respuesta.json()
    assert datos["estado"] == EstadoInspeccion.APROBADO
    assert datos["idExterno"] == "I-1"
    assert datos["anguloGrados"] == 180.5
    assert datos["limiteMinAplicado"] == 170 and datos["limiteMaxAplicado"] == 190
    assert datos["alertas"] == []
    assert Inspeccion.objects.get(pk=datos["id"]).angulo_grados == Decimal("180.50")


def test_la_inspeccion_queda_asociada_al_token_que_la_envio(cliente, lote):
    """D-08."""
    datos = enviar(cliente).json()

    assert Inspeccion.objects.get(pk=datos["id"]).token_ingesta.nombre_cliente == "Simulador planta"


def test_un_rechazo_responde_con_su_alerta_critica(cliente, lote):
    datos = enviar(cliente, anguloGrados=195).json()

    assert datos["estado"] == EstadoInspeccion.RECHAZADO
    assert [a["severidad"] for a in datos["alertas"]] == [SeveridadAlerta.CRITICA]
    assert "195,00°" in datos["alertas"][0]["mensaje"]


def test_el_estado_origen_es_opcional(cliente, lote):
    assert enviar(cliente, estadoOrigen=None).status_code == 201


# ---------- 400 Bad Request (CP-06, RF-07) ----------

@pytest.mark.parametrize("campo", ["idExterno", "codigoLote", "codigoBatch", "anguloGrados", "timestampCaptura"])
def test_un_campo_obligatorio_faltante_responde_400_con_su_nombre(cliente, lote, campo):
    respuesta = enviar(cliente, **{campo: None})

    assert respuesta.status_code == 400
    assert campo in respuesta.json()
    assert not Inspeccion.objects.exists()


@pytest.mark.parametrize("campo, valor", [
    ("anguloGrados", "abc"),
    ("anguloGrados", -1),
    ("anguloGrados", 360),
    ("anguloGrados", 180.123),          # más de 2 decimales
    ("timestampCaptura", "ayer"),
    ("idExterno", "x" * 61),            # más largo que la columna
])
def test_un_dato_invalido_responde_400_con_su_nombre(cliente, lote, campo, valor):
    respuesta = enviar(cliente, **{campo: valor})

    assert respuesta.status_code == 400
    assert list(respuesta.json()) == [campo]


def test_un_lote_inexistente_responde_400(cliente, lote):
    respuesta = enviar(cliente, codigoLote="L-999")

    assert respuesta.status_code == 400
    assert "L-999" in respuesta.json()["codigoLote"][0]


def test_un_lote_cerrado_responde_400(cliente, lote):
    """RN-06."""
    lote.estado = EstadoLote.objects.get(nombre=EstadoLote.CERRADO)
    lote.save()

    respuesta = enviar(cliente)

    assert respuesta.status_code == 400
    assert "cerrado" in respuesta.json()["codigoLote"][0]


def test_un_cuerpo_que_no_es_json_responde_400(cliente, lote):
    respuesta = cliente.post(URL, "no es json", content_type="application/json")

    assert respuesta.status_code == 400


# ---------- 401 Unauthorized (CP-07, RF-06) ----------

def test_sin_token_responde_401(lote):
    respuesta = APIClient().post(URL, cuerpo(), format="json")

    assert respuesta.status_code == 401
    assert respuesta["WWW-Authenticate"] == "Token"
    assert not Inspeccion.objects.exists()


@pytest.mark.parametrize("cabecera", [
    "Token inventado123",
    "Token",                      # sin el token
    "Token uno dos",              # con espacios de más
    "Bearer algo",                # otro tipo de credencial
])
def test_un_token_invalido_responde_401(lote, cabecera):
    api = APIClient()
    api.credentials(HTTP_AUTHORIZATION=cabecera)

    assert api.post(URL, cuerpo(), format="json").status_code == 401
    assert not Inspeccion.objects.exists()


def test_un_token_revocado_responde_401(lote):
    registro, secreto = crear_token("Simulador viejo")
    revocar_token(registro)
    api = APIClient()
    api.credentials(HTTP_AUTHORIZATION=f"Token {secreto}")

    respuesta = api.post(URL, cuerpo(), format="json")

    assert respuesta.status_code == 401
    assert respuesta.json()["detail"] == "Token de ingesta inválido o revocado."


def test_una_sesion_de_usuario_no_reemplaza_al_token(lote):
    """Un administrador con sesión iniciada tampoco puede enviar inspecciones: la API exige token."""
    admin = Usuario.objects.create_user(email="admin@aza.cl", password="Zx9qLm2vTb", nombre_completo="Admin",
                                        rol=Rol.objects.get(nombre=Rol.ADMINISTRADOR))
    api = APIClient()
    api.force_login(admin)

    assert api.post(URL, cuerpo(), format="json").status_code == 401


# ---------- 409 Conflict (CP-08, RN-05) ----------

def test_un_duplicado_responde_409_con_el_id_existente(cliente, lote):
    primera = enviar(cliente).json()

    respuesta = enviar(cliente, anguloGrados=181)

    assert respuesta.status_code == 409
    assert respuesta.json()["codigo"] == "DUPLICADO"
    assert respuesta.json()["idExistente"] == primera["id"]
    assert Inspeccion.objects.count() == 1


# ---------- Otros métodos ----------

def test_get_no_esta_permitido(cliente, lote):
    assert cliente.get(URL).status_code == 405


# ---------- Comando crear_token_ingesta ----------

def test_el_comando_crea_un_token_que_sirve_para_la_api(lote, capsys):
    call_command("crear_token_ingesta", "Simulador planta")
    secreto = capsys.readouterr().out.splitlines()[2]  # 3ª línea: el token
    api = APIClient()
    api.credentials(HTTP_AUTHORIZATION=f"Token {secreto}")

    assert api.post(URL, cuerpo(), format="json").status_code == 201
