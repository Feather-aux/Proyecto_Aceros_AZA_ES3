"""Pruebas de carga del sistema con Locust (observaciones 4 y 14 del docente, ES3).

Simula la planta funcionando, con tres tipos de usuario:

- Camara: el sistema de captura. Envía una inspección por segundo a la API de ingesta (CU-13).
- Operador: tiene abierta la pantalla de monitoreo, que consulta el último resultado cada 2 s (CU-03).
- Supervisor: consulta historial, indicadores y comparaciones cada 5 a 15 s (CU-05 a CU-07).

Además, un único «Vigia» mide lo que pide RF-11: cuánto tarda una inspección recién enviada en aparecer
en el monitoreo. Envía una inspección a su propio lote y consulta el monitoreo cada 200 ms hasta verla;
el tiempo queda en la fila «VIGIA visible en monitoreo» de los resultados. La demora que percibe la
persona es, en el peor caso, ese tiempo más el intervalo de refresco de la pantalla (2 s).

Preparación (una vez por base): ver docs/carga.md (python manage.py preparar_carga).
Ejecución sin interfaz, 50 usuarios, 5 nuevos por segundo, 5 minutos:

    locust -f carga/locustfile.py --host https://<app>.azurewebsites.net --headless -u 50 -r 5 -t 5m \
           --csv carga/resultados/azure_50 --html carga/resultados/azure_50.html

Criterios de aceptación (se revisan al terminar; si no se cumplen, Locust sale con código 1):
errores < 1 %, p95 de las consultas del monitoreo y de la ingesta < 1000 ms y p95 del vigía < 1000 ms.
"""

import json
import os
import random
import re
import time
import uuid
from datetime import UTC, datetime

from locust import HttpUser, between, constant, constant_pacing, events, task

TOKEN = os.environ.get("CARGA_TOKEN", "")
LOTE = os.environ.get("CARGA_LOTE", "CARGA-CAMARAS")
LOTE_VIGIA = os.environ.get("CARGA_LOTE_VIGIA", "CARGA-VIGIA")
LOTE_VIGIA_ID = os.environ.get("CARGA_LOTE_VIGIA_ID", "")
CLAVE = os.environ.get("CARGA_CLAVE", "")
CUENTAS = {
    "Operador": os.environ.get("CARGA_OPERADOR", "carga-operador@aceros-aza.local"),
    "Supervisor": os.environ.get("CARGA_SUPERVISOR", "carga-supervisor@aceros-aza.local"),
}
P95_MAXIMO_MS = 1000
ERRORES_MAXIMO = 0.01
VIGIA = "VIGIA visible en monitoreo"


def _ahora_iso():
    return datetime.now(UTC).isoformat()


def _inspeccion(lote, batch, angulo=None):
    return {
        "idExterno": f"LOCUST-{uuid.uuid4().hex[:12]}",
        "codigoLote": lote,
        "codigoBatch": batch,
        # 90 % dentro de 170–190°, 10 % fuera: genera alertas como en la planta (azar de simulación, no de seguridad).
        "anguloGrados": angulo if angulo is not None else round(
            random.uniform(172, 188) if random.random() < 0.9 else random.uniform(192, 196), 2),  # nosec B311
        "timestampCaptura": _ahora_iso(),
    }


def _enviar(cliente, cuerpo):
    return cliente.post("/api/v1/inspecciones", data=json.dumps(cuerpo), name="API ingesta",
                        headers={"Authorization": f"Token {TOKEN}", "Content-Type": "application/json"})


class ConSesion(HttpUser):
    """Base para las personas: inicia sesión por el formulario, con su token CSRF, como un navegador."""

    abstract = True
    rol = ""

    def on_start(self):
        pagina = self.client.get("/accounts/login/", name="Login (formulario)")
        csrf = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', pagina.text)
        respuesta = self.client.post(
            "/accounts/login/", name="Login (enviar)", allow_redirects=False,
            data={"email": CUENTAS[self.rol], "password": CLAVE,
                  "csrfmiddlewaretoken": csrf.group(1) if csrf else ""},
            headers={"Referer": f"{self.host}/accounts/login/"},  # Django lo exige en HTTPS
        )
        if respuesta.status_code != 302:
            raise RuntimeError(f"No se pudo iniciar sesión como {self.rol} ({respuesta.status_code}).")


class Camara(HttpUser):
    weight = 2
    wait_time = constant_pacing(1)  # una inspección por segundo por cámara

    @task
    def enviar_inspeccion(self):
        _enviar(self.client, _inspeccion(LOTE, f"B-{int(time.time()) // 60}"))  # un batch por minuto


class Operador(ConSesion):
    weight = 6
    rol = "Operador"
    wait_time = constant_pacing(2)  # el mismo intervalo que la pantalla (monitoreo/views.py)

    @task(10)
    def refrescar_monitoreo(self):
        self.client.get("/monitoreo/ultimo/", name="Monitoreo: último (JSON)")

    @task(1)
    def abrir_monitoreo(self):
        self.client.get("/monitoreo/", name="Monitoreo: página")


class Supervisor(ConSesion):
    weight = 2
    rol = "Supervisor"
    wait_time = between(5, 15)

    @task(3)
    def historial(self):
        self.client.get("/monitoreo/historial/", name="Historial")

    @task(2)
    def indicadores(self):
        self.client.get("/reportes/indicadores/", name="Indicadores")

    @task(1)
    def trazabilidad(self):
        self.client.get("/reportes/trazabilidad/", name="Trazabilidad")


class Vigia(ConSesion):
    """Mide RF-11 bajo carga: desde que la cámara envía hasta que el monitoreo lo devuelve."""

    fixed_count = 1  # siempre uno, aparte del reparto por peso
    rol = "Supervisor"
    wait_time = constant(5)

    @task
    def medir_demora(self):
        batch = f"V-{uuid.uuid4().hex[:8]}"
        inicio = time.perf_counter()
        envio = _enviar(self.client, _inspeccion(LOTE_VIGIA, batch, angulo=180))
        if envio.status_code != 201:
            return
        while (time.perf_counter() - inicio) < 10:
            datos = self.client.get(f"/monitoreo/ultimo/?lote={LOTE_VIGIA_ID}", name="Vigía: consulta").json()
            if datos.get("batch") == batch:
                demora_ms = (time.perf_counter() - inicio) * 1000
                events.request.fire(request_type="RF-11", name=VIGIA, response_time=demora_ms,
                                    response_length=0, exception=None, context={})
                return
            time.sleep(0.2)
        events.request.fire(request_type="RF-11", name=VIGIA, response_time=10_000, response_length=0,
                            exception=TimeoutError("No apareció en 10 s"), context={})


@events.quitting.add_listener
def revisar_criterios(environment, **_):
    """Al terminar, aplica los criterios de aceptación y fija el código de salida."""
    stats = environment.stats
    fallas = []
    if stats.total.fail_ratio > ERRORES_MAXIMO:
        fallas.append(f"errores {stats.total.fail_ratio:.2%} > {ERRORES_MAXIMO:.0%}")
    for nombre, metodo in (("Monitoreo: último (JSON)", "GET"), ("API ingesta", "POST"), (VIGIA, "RF-11")):
        entrada = stats.get(nombre, metodo)
        if entrada.num_requests and entrada.get_response_time_percentile(0.95) > P95_MAXIMO_MS:
            fallas.append(f"p95 de «{nombre}» {entrada.get_response_time_percentile(0.95):.0f} ms > {P95_MAXIMO_MS} ms")
    if fallas:
        print("CRITERIOS NO CUMPLIDOS: " + "; ".join(fallas))
        environment.process_exit_code = 1
    else:
        print("Criterios cumplidos: errores < 1 % y p95 < 1 s en monitoreo, ingesta y vigía.")
