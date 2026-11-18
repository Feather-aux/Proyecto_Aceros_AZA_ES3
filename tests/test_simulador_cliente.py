"""Pruebas del cliente HTTP del simulador (módulo 7 · contrato K-7 · RNF-12).

Dos niveles:
- Servidor falso: un servidor HTTP mínimo en un hilo que responde lo que la prueba pide
  (500, 401, demora, JSON roto...). Permite provocar fallas que la API real no tiene.
- API real: live_server de pytest-django levanta el sistema completo en un puerto local y
  el cliente le envía resultados por HTTP de verdad (de punta a punta).
"""

import json
import sys
import threading
import time
from datetime import datetime
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from zoneinfo import ZoneInfo

import pytest

from inspecciones.models import EstadoInspeccion, Inspeccion
from inspecciones.servicios_tokens import crear_token, revocar_token
from produccion.models import Lote
from recetas.models import Receta
from simulador.cliente import (
    DESCARTAR,
    DETENER,
    LISTO,
    REINTENTAR,
    RUTA_INGESTA,
    ClienteIngesta,
    clasificar,
)
from simulador.generador import ConfiguracionGenerador, Generador

INICIO = datetime(2026, 11, 14, 8, 0, tzinfo=ZoneInfo("America/Santiago"))


def resultados(cantidad=1, **cambios):
    datos = dict(codigo_lote="L-001", limite_min=Decimal(170), limite_max=Decimal(190), inicio=INICIO)
    datos.update(cambios)
    return Generador(ConfiguracionGenerador(**datos), semilla=3).generar(cantidad)


# ---------- clasificar(): la tabla del contrato ----------

@pytest.mark.parametrize("codigo, accion", [
    (201, LISTO), (409, LISTO),
    (400, DESCARTAR), (422, DESCARTAR), (413, DESCARTAR),
    (401, DETENER), (403, DETENER), (404, DETENER), (405, DETENER),
    (408, REINTENTAR), (429, REINTENTAR), (500, REINTENTAR), (502, REINTENTAR), (503, REINTENTAR),
    (200, REINTENTAR), (302, REINTENTAR),  # la API nunca responde así: no se da por guardado
])
def test_clasificar_sigue_la_tabla_del_contrato(codigo, accion):
    assert clasificar(codigo) == accion


# ---------- Servidor falso ----------

class _ServidorHTTP(ThreadingHTTPServer):
    """ThreadingHTTPServer que no deja hilos sueltos al terminar la prueba.

    Con demora, el cliente agota su espera y cierra la conexión; el hilo del servidor sigue durmiendo y,
    al despertar, escribe en un socket cerrado (BrokenPipeError). Si ese hilo quedaba vivo (daemon) e
    imprimía el error justo cuando Python se cerraba, pytest abortaba con código 134 aunque todo pasara.
    """

    daemon_threads = False  # server_close() espera a que terminen las peticiones en curso

    def handle_error(self, request, client_address):
        # Que el cliente cierre antes de la respuesta es justo lo que prueba la demora: no es un error.
        if isinstance(sys.exc_info()[1], ConnectionError):
            return
        super().handle_error(request, client_address)


class ServidorFalso:
    """Servidor HTTP en un hilo. `respuesta` = (código, cuerpo) y `demora` en segundos."""

    def __init__(self):
        self.respuesta = (201, {"id": 1, "estado": "Aprobado"})
        self.demora = 0
        self.recibidas = []
        servidor = self

        class Manejador(BaseHTTPRequestHandler):
            def do_POST(self):
                largo = int(self.headers.get("Content-Length", 0))
                servidor.recibidas.append({
                    "ruta": self.path,
                    "cabeceras": dict(self.headers),
                    "cuerpo": json.loads(self.rfile.read(largo)),
                })
                time.sleep(servidor.demora)
                codigo, cuerpo = servidor.respuesta
                datos = cuerpo if isinstance(cuerpo, bytes) else json.dumps(cuerpo).encode()
                self.send_response(codigo)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(datos)))
                self.end_headers()
                self.wfile.write(datos)

            def log_message(self, *args):  # silencio en la salida de pytest
                pass

        self.http = _ServidorHTTP(("127.0.0.1", 0), Manejador)
        self.url = f"http://127.0.0.1:{self.http.server_port}"
        self.hilo = threading.Thread(target=self.http.serve_forever, daemon=True)

    def __enter__(self):
        self.hilo.start()
        return self

    def __exit__(self, *exc):
        self.http.shutdown()
        self.http.server_close()


@pytest.fixture
def falso():
    with ServidorFalso() as servidor:
        yield servidor


def test_envia_post_json_con_el_token_a_la_ruta_del_contrato(falso):
    resultado = resultados()[0]

    ClienteIngesta(falso.url, "secreto123").enviar(resultado)

    recibida = falso.recibidas[0]
    assert recibida["ruta"] == RUTA_INGESTA
    assert recibida["cabeceras"]["Authorization"] == "Token secreto123"
    assert recibida["cabeceras"]["Content-Type"] == "application/json"
    assert recibida["cuerpo"] == resultado


def test_una_url_con_barra_final_no_duplica_la_barra(falso):
    ClienteIngesta(falso.url + "/", "t").enviar(resultados()[0])

    assert falso.recibidas[0]["ruta"] == RUTA_INGESTA


@pytest.mark.parametrize("codigo, cuerpo, accion, texto", [
    (201, {"id": 7, "estado": "Rechazado"}, LISTO, "inspección 7 Rechazado"),
    (409, {"codigo": "DUPLICADO", "idExistente": 7}, LISTO, "ya registrada como 7"),
    (400, {"anguloGrados": ["El ángulo debe ser menor que 360."]}, DESCARTAR, "anguloGrados"),
    (401, {"detail": "Token de ingesta inválido o revocado."}, DETENER, "inválido o revocado"),
    (500, b"<html>Error</html>", REINTENTAR, "HTTP 500"),
    (503, b"", REINTENTAR, "HTTP 503"),
])
def test_interpreta_cada_respuesta(falso, codigo, cuerpo, accion, texto):
    falso.respuesta = (codigo, cuerpo)

    respuesta = ClienteIngesta(falso.url, "t").enviar(resultados()[0])

    assert respuesta.accion == accion
    assert respuesta.codigo_http == codigo
    assert texto in respuesta.detalle


def test_un_cuerpo_que_no_es_json_no_rompe_el_cliente(falso):
    falso.respuesta = (502, b"Bad Gateway")

    respuesta = ClienteIngesta(falso.url, "t").enviar(resultados()[0])

    assert respuesta.cuerpo is None
    assert respuesta.accion == REINTENTAR


def test_si_el_servidor_tarda_demasiado_se_reintenta(falso):
    falso.demora = 1

    respuesta = ClienteIngesta(falso.url, "t", tiempo_espera=0.2).enviar(resultados()[0])

    assert respuesta.accion == REINTENTAR
    assert respuesta.codigo_http is None


def test_al_cerrar_el_servidor_falso_no_quedan_hilos_sueltos():
    """Regresión del CI (exit 134): ningún hilo del servidor sigue vivo después de la prueba."""
    with ServidorFalso() as falso:
        falso.demora = 1.5  # más que lo que tarda shutdown() en detener el servidor (hasta 0,5 s)
        ClienteIngesta(falso.url, "t", tiempo_espera=0.1).enviar(resultados()[0])

    sueltos = [hilo for hilo in threading.enumerate() if "process_request_thread" in hilo.name]
    assert sueltos == []


def test_sin_servidor_se_reintenta():
    """Simula un corte de red: nadie escucha en ese puerto."""
    servidor = ServidorFalso()
    url = servidor.url
    servidor.http.server_close()  # se cierra sin haber atendido nunca

    respuesta = ClienteIngesta(url, "t", tiempo_espera=1).enviar(resultados()[0])

    assert respuesta.accion == REINTENTAR
    assert respuesta.codigo_http is None
    assert respuesta.detalle.startswith("Sin respuesta")


@pytest.mark.parametrize("url, token", [
    ("http://localhost:8000", ""),
    ("http://localhost:8000", "   "),
    ("localhost:8000", "t"),          # falta el esquema
    ("ftp://localhost", "t"),
])
def test_una_configuracion_invalida_se_rechaza(url, token):
    with pytest.raises(ValueError):
        ClienteIngesta(url, token)


def test_el_token_no_aparece_al_mostrar_el_cliente():
    cliente = ClienteIngesta("http://localhost:8000", "muy-secreto")

    assert "muy-secreto" not in repr(cliente)


# ---------- API real (de punta a punta) ----------
# live_server corre el sistema en otro hilo, con su propia conexión a la base: necesita
# transaction=True (datos realmente guardados). El fixture `catalogos` (tests/conftest.py)
# vuelve a cargar los catálogos que esas pruebas vacían al terminar.

punta_a_punta = pytest.mark.django_db(transaction=True)


@pytest.fixture
def lote_y_token(catalogos):
    receta = Receta.objects.create(codigo="R-06", espesor_mm=Decimal(6), materialidad="SAE 1008",
                                   limite_min=Decimal(170), limite_max=Decimal(190))
    Lote.objects.create(codigo="L-001", receta=receta)
    registro, token = crear_token("Simulador de prueba")
    return registro, token


@punta_a_punta
def test_de_punta_a_punta_los_resultados_quedan_registrados(live_server, lote_y_token):
    _registro, token = lote_y_token
    cliente = ClienteIngesta(live_server.url, token)
    enviados = resultados(10, proporcion_rechazo=0.3)

    respuestas = [cliente.enviar(r) for r in enviados]

    assert all(r.accion == LISTO and r.codigo_http == 201 for r in respuestas)
    assert Inspeccion.objects.count() == 10
    rechazos = sum(r["estadoOrigen"] == "NOK" for r in enviados)
    assert Inspeccion.objects.filter(estado__nombre=EstadoInspeccion.RECHAZADO).count() == rechazos


@punta_a_punta
def test_de_punta_a_punta_reenviar_no_duplica(live_server, lote_y_token):
    """RNF-12: si el simulador reintenta algo que sí llegó, la API responde 409 y el cliente lo da por listo."""
    _registro, token = lote_y_token
    cliente = ClienteIngesta(live_server.url, token)
    resultado = resultados()[0]

    primera, segunda = cliente.enviar(resultado), cliente.enviar(resultado)

    assert (primera.codigo_http, segunda.codigo_http) == (201, 409)
    assert segunda.listo
    assert Inspeccion.objects.count() == 1


@punta_a_punta
def test_de_punta_a_punta_un_token_revocado_detiene_el_envio(live_server, lote_y_token):
    registro, token = lote_y_token
    revocar_token(registro)

    respuesta = ClienteIngesta(live_server.url, token).enviar(resultados()[0])

    assert (respuesta.codigo_http, respuesta.accion) == (401, DETENER)
    assert not Inspeccion.objects.exists()


@punta_a_punta
def test_de_punta_a_punta_un_lote_inexistente_se_descarta(live_server, lote_y_token):
    _registro, token = lote_y_token

    respuesta = ClienteIngesta(live_server.url, token).enviar(resultados(codigo_lote="L-999")[0])

    assert (respuesta.codigo_http, respuesta.accion) == (400, DESCARTAR)
    assert "L-999" in respuesta.detalle
