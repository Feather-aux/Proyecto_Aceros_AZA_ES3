"""Programa del simulador: python -m simulador (módulo 7 · RNF-12 · CP-36).

Une las tres partes en un ciclo, como lo haría la cámara de la planta:

    generar un resultado → guardarlo en la cola → enviar los pendientes → esperar → repetir

Ejemplo (token en una variable de entorno, para que no quede en el historial de la terminal):

    $env:SIMULADOR_TOKEN = "<token>"          # PowerShell
    python -m simulador --lote L-001 --limite-min 170 --limite-max 190 --pausa 3

Ver docs/simulador.md para todas las opciones y la prueba manual CP-36.
"""

import argparse
import os
import sys
import time
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from .cliente import ClienteIngesta
from .cola import ColaLocal, procesar
from .generador import ConfiguracionGenerador, Generador

ZONA = ZoneInfo("America/Santiago")
# bandit B105 cree que es una contraseña: es solo el nombre de la variable de entorno.
VARIABLE_TOKEN = "SIMULADOR_TOKEN"  # nosec B105

# Códigos de salida del programa (útiles en scripts y en las pruebas).
SALIDA_OK = 0
SALIDA_CONFIGURACION = 2   # token o URL mal configurados (la API respondió DETENER)


def _decimal(texto):
    try:
        return Decimal(texto.replace(",", "."))
    except InvalidOperation:
        raise argparse.ArgumentTypeError(f"«{texto}» no es un número") from None


def _no_negativo(texto):
    valor = float(texto.replace(",", "."))
    if valor < 0:
        raise argparse.ArgumentTypeError("debe ser 0 o mayor")
    return valor


def crear_parser():
    p = argparse.ArgumentParser(
        prog="python -m simulador",
        description="Simulador del sistema de captura: genera inspecciones y las envía a la API de ingesta.",
    )
    p.add_argument("--url", default="http://127.0.0.1:8000", help="URL base del sistema (por defecto: %(default)s)")
    p.add_argument("--token", help=f"Token de ingesta. Mejor usar la variable de entorno {VARIABLE_TOKEN}.")
    p.add_argument("--lote", help="Código de un lote ABIERTO (gestión de lotes).")
    p.add_argument("--limite-min", type=_decimal, help="Límite mínimo de la receta del lote, en grados.")
    p.add_argument("--limite-max", type=_decimal, help="Límite máximo de la receta del lote, en grados.")
    p.add_argument("--pausa", type=_no_negativo, default=60.0,
                   help="Segundos entre una inspección y la siguiente "
                        "(por defecto: %(default)s, aprox. 1 batch por minuto).")
    p.add_argument("--cantidad", type=int, default=0,
                   help="Cuántas inspecciones generar (0 = sin fin, Ctrl+C para parar).")
    p.add_argument("--rechazo", type=float, default=0.08, help="Proporción de rechazos (por defecto: %(default)s).")
    p.add_argument("--cercano", type=float, default=0.12,
                   help="Proporción de aprobados cerca del límite (por defecto: %(default)s).")
    p.add_argument("--semilla", type=int, help="Semilla para repetir exactamente la misma simulación.")
    p.add_argument("--cola", default="cola_simulador.sqlite3",
                   help="Archivo de la cola local (por defecto: %(default)s, en la carpeta actual).")
    p.add_argument("--tiempo-espera", type=float, default=5.0,
                   help="Segundos máximos por envío (por defecto: %(default)s).")
    p.add_argument("--solo-enviar", action="store_true",
                   help="No generar: solo enviar lo que quedó en la cola (por ejemplo, tras un corte de red).")
    p.add_argument("--estado", action="store_true", help="Mostrar el estado de la cola y salir.")
    p.add_argument("--sin-imagen", action="store_true",
                   help="No enviar la foto sintética de cada captura (por defecto se envía, ~20 KB por batch).")
    return p


class Simulador:
    """El ciclo del programa. Recibe `dormir` y `reloj` para que las pruebas no esperen de verdad."""

    def __init__(self, args, salida=sys.stdout, dormir=time.sleep, reloj=None):
        self.args = args
        self.salida = salida
        self.dormir = dormir
        self.reloj = reloj or (lambda: datetime.now(ZONA))

    def escribir(self, texto):
        print(f"[{self.reloj():%H:%M:%S}] {texto}", file=self.salida, flush=True)

    def mostrar_estado(self, cola):
        self.escribir(f"Cola {self.args.cola}: {cola.cantidad()} pendientes, "
                      f"{cola.cantidad_descartados()} descartados.")
        for pendiente in cola.pendientes(limite=5):
            r = pendiente.resultado
            self.escribir(f"  {r['codigoLote']} {r['codigoBatch']} · {pendiente.intentos} intentos · "
                          f"{pendiente.ultimo_error or 'aún sin enviar'}")
        return SALIDA_OK

    def ejecutar(self):
        a = self.args
        with ColaLocal(a.cola) as cola:
            if a.estado:
                return self.mostrar_estado(cola)

            self.cliente = ClienteIngesta(a.url, a.token, tiempo_espera=a.tiempo_espera)
            if a.solo_enviar:
                return self._enviar(cola)

            generador = Generador(ConfiguracionGenerador(
                codigo_lote=a.lote, limite_min=a.limite_min, limite_max=a.limite_max, inicio=self.reloj(),
                intervalo=timedelta(seconds=max(a.pausa, 1)), proporcion_rechazo=a.rechazo,
                proporcion_cercano=a.cercano, primer_batch=cola.ultimo_batch(a.lote) + 1,
                con_imagen=not a.sin_imagen,
            ), semilla=a.semilla)
            self.escribir(f"Simulador -> {self.cliente.url} · lote {a.lote} · límites {a.limite_min}–{a.limite_max}° · "
                          f"cola {a.cola} ({cola.cantidad()} pendientes)")

            generadas = 0
            try:
                while a.cantidad == 0 or generadas < a.cantidad:
                    resultado = generador.siguiente(capturada_en=self.reloj())
                    cola.agregar(resultado, numero_batch=generador.numero_actual)
                    generadas += 1
                    self.escribir(f"{resultado['codigoBatch']} {resultado['anguloGrados']:.2f}° "
                                  f"({resultado['estadoOrigen']}) encolada")
                    codigo = self._enviar(cola)
                    if codigo != SALIDA_OK:
                        return codigo
                    if a.cantidad == 0 or generadas < a.cantidad:
                        self.dormir(a.pausa)
            except KeyboardInterrupt:
                self.escribir(f"Detenido con Ctrl+C. Quedan {cola.cantidad()} en la cola; "
                              "se enviarán la próxima vez (o con --solo-enviar).")
            return SALIDA_OK

    def _enviar(self, cola):
        resumen = procesar(cola, self.cliente)
        partes = []
        if resumen.enviados:
            partes.append(f"{resumen.enviados} enviada(s)")
        if resumen.descartados:
            partes.append(f"{resumen.descartados} descartada(s)")
        if resumen.conflictos:
            partes.append(f"{resumen.conflictos} CONFLICTO(S)")
        if resumen.sin_conexion:
            partes.append("SIN CONEXIÓN")
        partes.append(f"cola: {resumen.pendientes}")
        self.escribir(f"  -> {' · '.join(partes)} · {resumen.ultimo_detalle}".rstrip(" ·"))
        if resumen.conflictos:
            self.escribir("  ATENCIÓN: el sistema ya tenía una medición con ese lote y batch, así que esta NO se "
                          "guardó. Use un lote propio para el simulador (ver --estado y docs/simulador.md).")
        if resumen.detenido:
            self.escribir("  La API rechazó la configuración (token o URL). Revise y vuelva a ejecutar; "
                          "los pendientes siguen en la cola.")
            return SALIDA_CONFIGURACION
        return SALIDA_OK


def validar(parser, args):
    """Reglas entre opciones que argparse no revisa solo."""
    args.token = (args.token or os.environ.get(VARIABLE_TOKEN, "")).strip()
    if args.estado:
        return
    if not args.token:
        parser.error(f"falta el token: use --token o la variable de entorno {VARIABLE_TOKEN} "
                     "(se crea con python manage.py crear_token_ingesta)")
    if args.solo_enviar:
        return
    faltan = [nombre for nombre, valor in
              (("--lote", args.lote), ("--limite-min", args.limite_min), ("--limite-max", args.limite_max))
              if valor is None]
    if faltan:
        parser.error(f"faltan opciones para generar: {', '.join(faltan)}")
    if args.cantidad < 0:
        parser.error("--cantidad debe ser 0 o mayor")


def main(argv=None, salida=None, dormir=time.sleep, reloj=None):
    # En consolas de Windows con codificación antigua, un carácter raro no debe detener el simulador.
    for flujo in (sys.stdout, sys.stderr):
        if hasattr(flujo, "reconfigure"):
            flujo.reconfigure(errors="replace")
    salida = salida or sys.stdout
    parser = crear_parser()
    args = parser.parse_args(argv)
    validar(parser, args)
    try:
        return Simulador(args, salida, dormir, reloj).ejecutar()
    except ValueError as error:  # configuración del generador o del cliente
        parser.error(str(error))


if __name__ == "__main__":
    sys.exit(main())
