"""Pruebas de la cola local persistente del simulador (módulo 7 · RNF-12 · CP-36).

Tres niveles:
- La cola sola (archivo SQLite en una carpeta temporal de pytest).
- procesar() con un cliente «de guion» que responde lo que la prueba indica.
- Escenario de corte de red de punta a punta: sin servidor todo queda en la cola; al
  volver la API real (live_server), todo llega en orden y sin duplicados (base de CP-36).
"""

from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from inspecciones.models import Inspeccion
from inspecciones.servicios_tokens import crear_token
from produccion.models import Lote
from recetas.models import Receta
from simulador.cliente import DESCARTAR, DETENER, LISTO, REINTENTAR, ClienteIngesta, RespuestaEnvio
from simulador.cola import ColaLocal, clave_de, procesar
from simulador.generador import ConfiguracionGenerador, Generador

INICIO = datetime(2026, 11, 14, 8, 0, tzinfo=ZoneInfo("America/Santiago"))


def resultados(cantidad):
    config = ConfiguracionGenerador(codigo_lote="L-001", limite_min=Decimal(170), limite_max=Decimal(190),
                                    inicio=INICIO)
    return Generador(config, semilla=5).generar(cantidad)


@pytest.fixture
def ruta(tmp_path):
    return tmp_path / "cola_simulador.sqlite3"


@pytest.fixture
def cola(ruta):
    with ColaLocal(ruta) as abierta:
        yield abierta


DUPLICADO = (LISTO, 409)  # lo que responde el cliente real ante un 409 de la API


class ClienteGuion:
    """Cliente falso: responde con las acciones de `guion` en orden y anota lo que recibió.

    Cada paso es una acción (con su código típico) o una tupla (acción, código HTTP).
    """

    def __init__(self, *guion):
        self.guion = list(guion)
        self.recibidos = []

    def enviar(self, resultado):
        self.recibidos.append(resultado)
        paso = self.guion.pop(0) if self.guion else LISTO
        codigos_tipicos = {LISTO: 201, DESCARTAR: 400, DETENER: 401, REINTENTAR: None}
        accion, codigo = paso if isinstance(paso, tuple) else (paso, codigos_tipicos[paso])
        return RespuestaEnvio(accion, codigo, None, f"{accion} {codigo}")


# ---------- La cola ----------

def test_agregar_y_leer_en_orden_de_llegada(cola):
    enviados = resultados(3)
    for r in enviados:
        cola.agregar(r)

    assert [p.resultado for p in cola.pendientes()] == enviados
    assert cola.cantidad() == 3


def test_un_resultado_no_se_encola_dos_veces(cola):
    r = resultados(1)[0]

    assert cola.agregar(r) is True
    assert cola.agregar(dict(r)) is False
    assert cola.cantidad() == 1


def test_la_clave_es_lote_batch_e_id_externo():
    r = resultados(1)[0]

    assert clave_de(r) == f"L-001|{r['codigoBatch']}|{r['idExterno']}"


def test_los_pendientes_sobreviven_a_cerrar_el_programa(ruta):
    """RNF-12: el archivo conserva la cola aunque el simulador se cierre o el equipo se reinicie."""
    enviados = resultados(5)
    with ColaLocal(ruta) as cola:
        for r in enviados:
            cola.agregar(r)

    with ColaLocal(ruta) as reabierta:
        assert [p.resultado for p in reabierta.pendientes()] == enviados


def test_pendientes_con_limite(cola):
    for r in resultados(5):
        cola.agregar(r)

    assert len(cola.pendientes(limite=2)) == 2


def test_el_json_conserva_los_datos_exactos(cola):
    r = resultados(1)[0]
    cola.agregar(r)

    guardado = cola.pendientes()[0].resultado
    assert guardado == r
    assert isinstance(guardado["anguloGrados"], float)


# ---------- procesar() ----------

def test_con_conexion_se_envia_todo_y_la_cola_queda_vacia(cola):
    for r in resultados(4):
        cola.agregar(r)
    cliente = ClienteGuion()

    resumen = procesar(cola, cliente)

    assert (resumen.enviados, resumen.pendientes, resumen.sin_conexion) == (4, 0, False)
    assert [r["codigoBatch"] for r in cliente.recibidos] == ["B-000001", "B-000002", "B-000003", "B-000004"]


def test_sin_conexion_no_se_pierde_nada_y_se_registra_el_intento(cola):
    for r in resultados(3):
        cola.agregar(r)

    resumen = procesar(cola, ClienteGuion(REINTENTAR))

    assert resumen.sin_conexion
    assert (resumen.enviados, resumen.pendientes) == (0, 3)
    primero = cola.pendientes()[0]
    assert (primero.intentos, primero.ultimo_error) == (1, "reintentar None")


def test_sin_conexion_se_deja_de_intentar_en_esa_vuelta(cola):
    """No se espera el tiempo límite con cada pendiente: un fallo de red corta la vuelta."""
    for r in resultados(5):
        cola.agregar(r)
    cliente = ClienteGuion(REINTENTAR, REINTENTAR, REINTENTAR)

    procesar(cola, cliente)

    assert len(cliente.recibidos) == 1


def test_al_volver_la_conexion_se_envia_lo_acumulado_en_orden(cola):
    for r in resultados(3):
        cola.agregar(r)
    procesar(cola, ClienteGuion(REINTENTAR))
    cliente = ClienteGuion()

    resumen = procesar(cola, cliente)

    assert (resumen.enviados, resumen.pendientes) == (3, 0)
    assert [r["codigoBatch"] for r in cliente.recibidos] == ["B-000001", "B-000002", "B-000003"]


def test_un_corte_a_mitad_de_camino_conserva_el_resto(cola):
    for r in resultados(4):
        cola.agregar(r)

    resumen = procesar(cola, ClienteGuion(LISTO, LISTO, REINTENTAR))

    assert (resumen.enviados, resumen.pendientes) == (2, 2)
    assert cola.pendientes()[0].resultado["codigoBatch"] == "B-000003"


def test_un_rechazo_400_se_guarda_aparte_y_se_sigue(cola):
    for r in resultados(3):
        cola.agregar(r)

    resumen = procesar(cola, ClienteGuion(LISTO, DESCARTAR, LISTO))

    assert (resumen.enviados, resumen.descartados, resumen.pendientes) == (2, 1, 0)
    (datos, detalle), = cola.descartados()
    assert datos["codigoBatch"] == "B-000002"
    assert detalle == "descartar 400"


def test_detener_corta_la_vuelta_y_conserva_el_pendiente(cola):
    for r in resultados(3):
        cola.agregar(r)

    resumen = procesar(cola, ClienteGuion(DETENER))

    assert resumen.detenido
    assert resumen.pendientes == 3


def test_procesar_con_maximo(cola):
    for r in resultados(5):
        cola.agregar(r)

    resumen = procesar(cola, ClienteGuion(), maximo=2)

    assert (resumen.enviados, resumen.pendientes) == (2, 3)


def test_una_accion_desconocida_no_borra_el_dato(cola):
    cola.agregar(resultados(1)[0])

    class ClienteRaro:
        def enviar(self, resultado):
            return RespuestaEnvio("otra", 299, None, "")

    with pytest.raises(ValueError):
        procesar(cola, ClienteRaro())
    assert cola.cantidad() == 1


# ---------- 409: reintento legítimo o conflicto ----------

def test_un_409_en_el_primer_envio_es_un_conflicto_y_no_se_da_por_enviado(cola):
    """Otra fuente ya usaba ese lote y batch: la medición NO se guardó y hay que avisarlo."""
    cola.agregar(resultados(1)[0])

    resumen = procesar(cola, ClienteGuion(DUPLICADO))

    assert (resumen.enviados, resumen.conflictos, resumen.pendientes) == (0, 1, 0)
    (_datos, detalle), = cola.descartados()
    assert detalle.startswith("CONFLICTO: L-001 B-000001")
    assert "CONFLICTO" in resumen.ultimo_detalle


def test_un_409_despues_de_un_intento_fallido_es_un_reintento_y_esta_listo(cola):
    """Sin respuesta la primera vez (quizás llegó): el 409 siguiente confirma que ya estaba guardada."""
    cola.agregar(resultados(1)[0])
    procesar(cola, ClienteGuion(REINTENTAR))

    resumen = procesar(cola, ClienteGuion(DUPLICADO))

    assert (resumen.enviados, resumen.conflictos) == (1, 0)
    assert cola.cantidad_descartados() == 0


def test_el_intento_se_anota_antes_de_enviar(cola):
    """Si el programa se corta tras enviar y antes de la respuesta, el próximo 409 no es un falso conflicto."""
    cola.agregar(resultados(1)[0])

    class ClienteQueSeCorta:
        def enviar(self, resultado):
            raise KeyboardInterrupt  # Ctrl+C justo mientras esperaba la respuesta

    with pytest.raises(KeyboardInterrupt):
        procesar(cola, ClienteQueSeCorta())
    assert cola.pendientes()[0].intentos == 1

    resumen = procesar(cola, ClienteGuion(DUPLICADO))
    assert (resumen.enviados, resumen.conflictos) == (1, 0)


def test_los_conflictos_no_detienen_la_vuelta(cola):
    for r in resultados(3):
        cola.agregar(r)

    resumen = procesar(cola, ClienteGuion(DUPLICADO, LISTO, LISTO))

    assert (resumen.conflictos, resumen.enviados, resumen.pendientes) == (1, 2, 0)


# ---------- Corte de red de punta a punta (base de CP-36) ----------

@pytest.mark.django_db(transaction=True)
def test_corte_de_red_y_recuperacion_contra_la_api_real(live_server, catalogos, cola):
    """Sin servidor, 6 mediciones quedan en la cola; al volver la API, llegan todas, en orden y una sola vez."""
    receta = Receta.objects.create(codigo="R-06", espesor_mm=Decimal(6), materialidad="SAE 1008",
                                   limite_min=Decimal(170), limite_max=Decimal(190))
    Lote.objects.create(codigo="L-001", receta=receta)
    _registro, token = crear_token("Simulador de prueba")
    enviados = resultados(6)

    # 1) Red caída: nadie escucha en el puerto 9 (descarte); cada medición se encola y no llega.
    caido = ClienteIngesta("http://127.0.0.1:9", token, tiempo_espera=1)
    for r in enviados:
        cola.agregar(r)
        assert procesar(cola, caido).sin_conexion
    assert cola.cantidad() == 6
    assert not Inspeccion.objects.exists()

    # 2) Vuelve la red: se envía lo acumulado.
    resumen = procesar(cola, ClienteIngesta(live_server.url, token))

    assert (resumen.enviados, resumen.pendientes) == (6, 0)
    guardadas = Inspeccion.objects.order_by("id").values_list("batch__codigo_externo", flat=True)
    assert list(guardadas) == [r["codigoBatch"] for r in enviados]

    # 3) Si por error se vuelven a encolar y enviar, la API responde 409 y nada se duplica. Como no son
    #    reintentos (la cola no los había enviado nunca), quedan como conflictos y no como enviados.
    for r in enviados:
        cola.agregar(r)
    resumen = procesar(cola, ClienteIngesta(live_server.url, token))
    assert (resumen.enviados, resumen.conflictos) == (0, 6)
    assert Inspeccion.objects.count() == 6
