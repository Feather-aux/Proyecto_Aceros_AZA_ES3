"""Pruebas del programa python -m simulador (módulo 7 · RNF-12 · CP-36).

El programa se llama con main([...]) como si fueran argumentos de la terminal. Se le pasan
`dormir` y `reloj` falsos para que las pruebas no esperen de verdad, y una salida en
memoria para leer lo que muestra.
"""

import io
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from inspecciones.models import Inspeccion
from inspecciones.servicios_tokens import crear_token, revocar_token
from produccion.models import Lote
from recetas.models import Receta
from simulador.__main__ import SALIDA_CONFIGURACION, SALIDA_OK, VARIABLE_TOKEN, main
from simulador.cola import ColaLocal
from simulador.generador import ConfiguracionGenerador, Generador

AHORA = datetime(2026, 11, 14, 10, 0, tzinfo=ZoneInfo("America/Santiago"))
URL_CAIDA = "http://127.0.0.1:9"  # nadie escucha en el puerto 9: simula la red caída


def reloj():
    return AHORA


class Dormir:
    """Anota cuántas veces y cuánto «durmió» el programa."""

    def __init__(self, interrumpir_en=None):
        self.llamadas = []
        self.interrumpir_en = interrumpir_en

    def __call__(self, segundos):
        self.llamadas.append(segundos)
        if self.interrumpir_en and len(self.llamadas) >= self.interrumpir_en:
            raise KeyboardInterrupt


def ejecutar(*argumentos, dormir=None):
    salida = io.StringIO()
    codigo = main(list(argumentos), salida=salida, dormir=dormir or Dormir(), reloj=reloj)
    return codigo, salida.getvalue()


@pytest.fixture
def ruta_cola(tmp_path):
    return str(tmp_path / "cola.sqlite3")


# Espera de las pruebas contra live_server. Con 1 s, un runner lento del CI agotaba la espera aunque la API
# respondiera bien, y el hilo del servidor seguía trabajando después de terminada la prueba. Contra URL_CAIDA
# no importa: la conexión se rechaza al instante.
TIEMPO_ESPERA = "10"


def generar(url, token, ruta_cola, cantidad, *extra, dormir=None):
    # --token=VALOR y no «--token VALOR»: secrets.token_urlsafe puede generar un token que empieza con «-»
    # (1 de cada 64) y argparse lo tomaría por otra opción.
    return ejecutar("--url", url, f"--token={token}", "--lote", "L-001", "--limite-min", "170",
                    "--limite-max", "190", "--cantidad", str(cantidad), "--pausa", "0",
                    "--cola", ruta_cola, "--tiempo-espera", TIEMPO_ESPERA, *extra, dormir=dormir)


# ---------- Opciones de la línea de comandos ----------

def test_sin_token_el_programa_termina_con_error(ruta_cola, monkeypatch, capsys):
    monkeypatch.delenv(VARIABLE_TOKEN, raising=False)

    with pytest.raises(SystemExit) as salida:
        ejecutar("--lote", "L-001", "--limite-min", "170", "--limite-max", "190", "--cola", ruta_cola)

    assert salida.value.code == 2
    assert "falta el token" in capsys.readouterr().err


def test_el_token_se_puede_leer_de_la_variable_de_entorno(ruta_cola, monkeypatch):
    monkeypatch.setenv(VARIABLE_TOKEN, "desde-entorno")

    codigo, salida = ejecutar("--url", URL_CAIDA, "--lote", "L-001", "--limite-min", "170", "--limite-max", "190",
                              "--cantidad", "1", "--pausa", "0", "--tiempo-espera", "1", "--cola", ruta_cola)

    assert codigo == SALIDA_OK
    assert "desde-entorno" not in salida  # el token nunca se muestra


@pytest.mark.parametrize("faltante", ["--lote", "--limite-min", "--limite-max"])
def test_para_generar_se_necesitan_lote_y_limites(ruta_cola, faltante, capsys):
    opciones = {"--lote": "L-001", "--limite-min": "170", "--limite-max": "190"}
    del opciones[faltante]
    argumentos = [x for par in opciones.items() for x in par]

    with pytest.raises(SystemExit):
        ejecutar("--token", "t", "--cola", ruta_cola, *argumentos)

    assert faltante in capsys.readouterr().err


def test_limites_invalidos_terminan_con_un_mensaje_claro(ruta_cola, capsys):
    with pytest.raises(SystemExit):
        ejecutar("--token", "t", "--lote", "L-001", "--limite-min", "190", "--limite-max", "170", "--cola", ruta_cola)

    assert "mínimo < máximo" in capsys.readouterr().err


def test_los_limites_aceptan_coma_decimal(ruta_cola):
    codigo, salida = ejecutar("--url", URL_CAIDA, "--token", "t", "--lote", "L-001", "--limite-min", "170,5",
                              "--limite-max", "190,5", "--cantidad", "1", "--pausa", "0", "--tiempo-espera", "1",
                              "--cola", ruta_cola)

    assert codigo == SALIDA_OK
    assert "170.5–190.5°" in salida


def test_estado_muestra_la_cola_sin_necesitar_token(ruta_cola, monkeypatch):
    monkeypatch.delenv(VARIABLE_TOKEN, raising=False)
    generar(URL_CAIDA, "t", ruta_cola, 2)

    codigo, salida = ejecutar("--estado", "--cola", ruta_cola)

    assert codigo == SALIDA_OK
    assert "2 pendientes" in salida
    assert "B-000001" in salida


def test_un_token_que_empieza_con_guion_se_acepta(ruta_cola):
    """Los tokens de crear_token pueden empezar con «-»; las pruebas los pasan como --token=VALOR."""
    codigo, salida = generar(URL_CAIDA, "-token-con-guion", ruta_cola, 1)

    assert codigo == SALIDA_OK
    assert "SIN CONEXIÓN" in salida

# ---------- El ciclo ----------

def test_sin_red_las_mediciones_quedan_en_la_cola(ruta_cola):
    codigo, salida = generar(URL_CAIDA, "t", ruta_cola, 3)

    assert codigo == SALIDA_OK
    assert salida.count("SIN CONEXIÓN") == 3
    with ColaLocal(ruta_cola) as cola:
        assert cola.cantidad() == 3


def test_espera_la_pausa_entre_mediciones_pero_no_despues_de_la_ultima(ruta_cola):
    dormir = Dormir()

    ejecutar("--url", URL_CAIDA, "--token", "t", "--lote", "L-001", "--limite-min", "170", "--limite-max", "190",
             "--cantidad", "3", "--pausa", "2.5", "--tiempo-espera", "1", "--cola", ruta_cola, dormir=dormir)

    assert dormir.llamadas == [2.5, 2.5]


def test_ctrl_c_termina_bien_y_avisa_lo_pendiente(ruta_cola):
    codigo, salida = generar(URL_CAIDA, "t", ruta_cola, 0, dormir=Dormir(interrumpir_en=2))

    assert codigo == SALIDA_OK
    assert "Detenido con Ctrl+C" in salida
    assert "Quedan 2 en la cola" in salida


def test_al_reiniciar_continua_la_numeracion_de_batches(ruta_cola):
    """Si empezara de nuevo en B-000001, la API respondería 409 y las mediciones nuevas se perderían."""
    generar(URL_CAIDA, "t", ruta_cola, 2)
    generar(URL_CAIDA, "t", ruta_cola, 2)

    with ColaLocal(ruta_cola) as cola:
        batches = [p.resultado["codigoBatch"] for p in cola.pendientes()]
        assert batches == ["B-000001", "B-000002", "B-000003", "B-000004"]
        assert cola.ultimo_batch("L-001") == 4


def test_la_numeracion_es_independiente_por_lote(ruta_cola):
    generar(URL_CAIDA, "t", ruta_cola, 2)

    with ColaLocal(ruta_cola) as cola:
        assert cola.ultimo_batch("L-002") == 0


def test_la_hora_de_captura_es_la_del_reloj(ruta_cola):
    generar(URL_CAIDA, "t", ruta_cola, 1)

    with ColaLocal(ruta_cola) as cola:
        assert cola.pendientes()[0].resultado["timestampCaptura"] == AHORA.isoformat()


# ---------- Partes nuevas de la cola y el generador ----------

def test_el_contador_nunca_retrocede(ruta_cola):
    with ColaLocal(ruta_cola) as cola:
        r = {"codigoLote": "L-001", "codigoBatch": "B-000010", "idExterno": "B-000010-1"}
        cola.agregar(r, numero_batch=10)
        cola.agregar({**r, "codigoBatch": "B-000003", "idExterno": "B-000003-1"}, numero_batch=3)

        assert cola.ultimo_batch("L-001") == 10


def test_el_generador_usa_la_hora_que_se_le_indica():
    g = Generador(ConfiguracionGenerador(codigo_lote="L", limite_min=Decimal(170), limite_max=Decimal(190),
                                         inicio=AHORA))
    otra = datetime(2026, 11, 15, 9, 30, tzinfo=ZoneInfo("America/Santiago"))

    assert g.siguiente(capturada_en=otra)["timestampCaptura"] == otra.isoformat()
    assert g.numero_actual == 1
    with pytest.raises(ValueError):
        g.siguiente(capturada_en=datetime(2026, 11, 15, 9, 30))


# ---------- Con la API real (de punta a punta) ----------

@pytest.fixture
def lote_y_token(catalogos):
    receta = Receta.objects.create(codigo="R-06", espesor_mm=Decimal(6), materialidad="SAE 1008",
                                   limite_min=Decimal(170), limite_max=Decimal(190))
    Lote.objects.create(codigo="L-001", receta=receta)
    return crear_token("Simulador de prueba")


@pytest.mark.django_db(transaction=True)
def test_de_punta_a_punta_genera_y_registra(live_server, lote_y_token, ruta_cola):
    _registro, token = lote_y_token

    codigo, salida = generar(live_server.url, token, ruta_cola, 5)

    assert codigo == SALIDA_OK
    assert salida.count("HTTP 201") == 5
    assert Inspeccion.objects.count() == 5


@pytest.mark.django_db(transaction=True)
def test_de_punta_a_punta_corte_y_solo_enviar(live_server, lote_y_token, ruta_cola):
    """CP-36 automatizado con el programa: 4 mediciones sin red; --solo-enviar las entrega todas al volver."""
    _registro, token = lote_y_token
    generar(URL_CAIDA, token, ruta_cola, 4)
    assert not Inspeccion.objects.exists()

    codigo, salida = ejecutar("--url", live_server.url, f"--token={token}", "--solo-enviar", "--cola", ruta_cola)

    assert codigo == SALIDA_OK
    assert "4 enviada(s)" in salida
    assert list(Inspeccion.objects.order_by("id").values_list("batch__codigo_externo", flat=True)) == [
        "B-000001", "B-000002", "B-000003", "B-000004"]


@pytest.mark.django_db(transaction=True)
def test_de_punta_a_punta_un_token_revocado_detiene_el_programa(live_server, lote_y_token, ruta_cola):
    registro, token = lote_y_token
    revocar_token(registro)

    codigo, salida = generar(live_server.url, token, ruta_cola, 3)

    assert codigo == SALIDA_CONFIGURACION
    assert "token o URL" in salida
    with ColaLocal(ruta_cola) as cola:
        assert cola.cantidad() == 1  # se detuvo en la primera; la medición no se perdió


# ---------- Códigos de batch que no chocan (corrección del 20-nov) ----------

@pytest.mark.django_db(transaction=True)
def test_de_punta_a_punta_otra_cola_en_el_mismo_lote_avisa_el_conflicto(live_server, lote_y_token, tmp_path):
    """Dos colas distintas en el mismo lote repiten B-000001: la segunda debe avisar, no darlo por enviado."""
    _registro, token = lote_y_token
    generar(live_server.url, token, str(tmp_path / "primera.sqlite3"), 2)

    codigo, salida = generar(live_server.url, token, str(tmp_path / "segunda.sqlite3"), 2)

    assert codigo == SALIDA_OK
    assert salida.count("CONFLICTO(S)") == 2
    assert "ATENCIÓN" in salida
    assert Inspeccion.objects.count() == 2  # nada se duplicó ni se sobrescribió
    with ColaLocal(str(tmp_path / "segunda.sqlite3")) as cola:
        assert cola.cantidad_descartados() == 2  # los conflictos quedan registrados, no se pierden en silencio


@pytest.mark.django_db(transaction=True)
def test_de_punta_a_punta_simular_sobre_un_lote_de_demostracion_no_pierde_mediciones(live_server, catalogos,
                                                                                    ruta_cola):
    """El error original: generar_datos_demo y el simulador usaban los mismos códigos B-000001...

    Las primeras mediciones del simulador en DEMOSIM-L-002 respondían 409 y se perdían. Ahora los datos
    de demostración usan DEMO-B-, y el simulador registra todas las suyas.
    """
    from inspecciones import datos_demo
    from usuarios.models import Rol, Usuario

    admin = Usuario.objects.create_user("admin@aza.cl", "Zx9qLm2vTb", nombre_completo="Admin",
                                        rol=Rol.objects.get(nombre=Rol.ADMINISTRADOR))
    datos_demo.generar(admin, horas=1, intervalo_minutos=10)
    lote = Lote.objects.get(codigo=f"{datos_demo.PREFIJO}L-002")
    antes = Inspeccion.objects.filter(batch__lote=lote).count()
    _registro, token = crear_token("Simulador de prueba")

    codigo, salida = ejecutar("--url", live_server.url, "--token", token, "--lote", lote.codigo,
                              "--limite-min", str(lote.receta.limite_min), "--limite-max", str(lote.receta.limite_max),
                              "--cantidad", "4", "--pausa", "0", "--cola", ruta_cola)

    assert codigo == SALIDA_OK
    assert "CONFLICTO" not in salida
    assert salida.count("HTTP 201") == 4
    assert Inspeccion.objects.filter(batch__lote=lote).count() == antes + 4
    assert Inspeccion.objects.filter(batch__lote=lote, token_ingesta__isnull=False).count() == 4
