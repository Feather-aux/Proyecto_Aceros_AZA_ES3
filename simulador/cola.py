"""Cola local persistente del simulador (módulo 7 · RNF-12 · CP-36).

RNF-12 (ES1): «Ante una pérdida de conexión […] se deben encolar o almacenar
transitoriamente los eventos sin perder mediciones del simulador».

Patrón «guardar y después enviar» (store and forward):
    1. Cada resultado se guarda primero en un archivo SQLite local.
    2. procesar() envía los pendientes en el orden en que se capturaron.
    3. Un resultado sale de la cola SOLO cuando la API confirma (201 o 409) o lo rechaza
       por inválido (400, se guarda aparte como descartado). Si no hay red, se queda.

Como es un archivo, los pendientes sobreviven aunque el programa se cierre o el
computador se reinicie. Solo usa la biblioteca estándar (sqlite3, json).
"""

import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime

from .cliente import DESCARTAR, DETENER, LISTO, REINTENTAR

ESQUEMA = """
CREATE TABLE IF NOT EXISTS pendiente (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,   -- orden de llegada (FIFO)
    clave        TEXT NOT NULL UNIQUE,                -- lote|batch|idExterno: no se encola dos veces
    datos        TEXT NOT NULL,                       -- el resultado en JSON, tal como se enviará
    encolado_en  TEXT NOT NULL,
    intentos     INTEGER NOT NULL DEFAULT 0,
    ultimo_error TEXT
);
CREATE TABLE IF NOT EXISTS descartado (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    clave         TEXT NOT NULL,
    datos         TEXT NOT NULL,
    detalle       TEXT NOT NULL,                      -- por qué lo rechazó la API (400)
    descartado_en TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS contador (
    codigo_lote  TEXT PRIMARY KEY,                    -- último número de batch generado por lote
    ultimo_batch INTEGER NOT NULL                     -- al reiniciar, se continúa desde aquí (RN-05)
);
"""


def clave_de(resultado):
    """Identifica un resultado igual que la API (RN-05): lote, batch e identificador externo."""
    return "|".join(str(resultado[campo]).strip() for campo in ("codigoLote", "codigoBatch", "idExterno"))


def _ahora():
    return datetime.now(UTC).isoformat()


@dataclass
class Pendiente:
    id: int
    resultado: dict
    intentos: int
    ultimo_error: str | None


@dataclass
class ResumenEnvio:
    """Lo que pasó en una llamada a procesar()."""

    enviados: int = 0       # LISTO: la API los tiene (201, o 409 de un reintento)
    descartados: int = 0    # DESCARTAR: inválidos, guardados en la tabla descartado
    conflictos: int = 0     # 409 en el PRIMER envío: el código ya era de otra medición; esta no se guardó
    pendientes: int = 0     # los que siguen en la cola al terminar
    detenido: bool = False  # DETENER: token o URL mal configurados
    sin_conexion: bool = False  # REINTENTAR: se dejó de intentar hasta la próxima vuelta
    ultimo_detalle: str = ""


class ColaLocal:
    """Cola FIFO guardada en un archivo SQLite. Usar con `with ColaLocal(ruta) as cola:`."""

    def __init__(self, ruta):
        self.ruta = str(ruta)
        self._conexion = sqlite3.connect(self.ruta)
        self._conexion.executescript(ESQUEMA)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.cerrar()

    def cerrar(self):
        self._conexion.close()

    # ---------- escritura ----------
    # Cada método confirma (commit) al terminar: si el programa se corta, lo ya hecho queda en el archivo.

    def agregar(self, resultado, numero_batch=None):
        """Guarda un resultado. Devuelve False si ya estaba en la cola (no se duplica).

        Si se indica `numero_batch`, en la MISMA transacción se anota como último batch del
        lote: así, tras un reinicio, el simulador nunca vuelve a usar un número ya generado.
        Si se repitiera, la API respondería 409 y la medición nueva se perdería en silencio.
        """
        with self._conexion:
            cursor = self._conexion.execute(
                "INSERT OR IGNORE INTO pendiente (clave, datos, encolado_en) VALUES (?, ?, ?)",
                (clave_de(resultado), json.dumps(resultado, ensure_ascii=False), _ahora()),
            )
            if numero_batch is not None:
                self._conexion.execute(
                    "INSERT INTO contador (codigo_lote, ultimo_batch) VALUES (?, ?) "
                    "ON CONFLICT (codigo_lote) DO UPDATE SET ultimo_batch = MAX(ultimo_batch, excluded.ultimo_batch)",
                    (resultado["codigoLote"], numero_batch),
                )
        return cursor.rowcount == 1

    def ultimo_batch(self, codigo_lote):
        """Último número de batch generado para ese lote (0 si nunca se generó uno)."""
        fila = self._conexion.execute(
            "SELECT ultimo_batch FROM contador WHERE codigo_lote = ?", (codigo_lote,)).fetchone()
        return fila[0] if fila else 0

    def quitar(self, pendiente_id):
        with self._conexion:
            self._conexion.execute("DELETE FROM pendiente WHERE id = ?", (pendiente_id,))

    def marcar_intento(self, pendiente_id):
        """Cuenta un intento ANTES de enviar. Si el programa se corta tras enviar y antes de recibir la
        respuesta, el intento ya quedó anotado: el próximo 409 se reconoce como un reintento legítimo."""
        with self._conexion:
            self._conexion.execute("UPDATE pendiente SET intentos = intentos + 1 WHERE id = ?", (pendiente_id,))

    def registrar_fallo(self, pendiente_id, detalle):
        with self._conexion:
            self._conexion.execute("UPDATE pendiente SET ultimo_error = ? WHERE id = ?", (detalle, pendiente_id))

    def descartar(self, pendiente, detalle):
        """Mueve un pendiente a la tabla descartado en una sola transacción (no se pierde el registro)."""
        with self._conexion:
            self._conexion.execute(
                "INSERT INTO descartado (clave, datos, detalle, descartado_en) VALUES (?, ?, ?, ?)",
                (clave_de(pendiente.resultado), json.dumps(pendiente.resultado, ensure_ascii=False),
                 detalle, _ahora()),
            )
            self._conexion.execute("DELETE FROM pendiente WHERE id = ?", (pendiente.id,))

    # ---------- lectura ----------

    def pendientes(self, limite=None):
        """Los pendientes en orden de llegada (el más antiguo primero)."""
        consulta = "SELECT id, datos, intentos, ultimo_error FROM pendiente ORDER BY id"
        parametros = ()
        if limite is not None:
            consulta += " LIMIT ?"
            parametros = (limite,)
        return [Pendiente(fila[0], json.loads(fila[1]), fila[2], fila[3])
                for fila in self._conexion.execute(consulta, parametros)]

    def cantidad(self):
        return self._conexion.execute("SELECT COUNT(*) FROM pendiente").fetchone()[0]

    def cantidad_descartados(self):
        return self._conexion.execute("SELECT COUNT(*) FROM descartado").fetchone()[0]

    def descartados(self):
        filas = self._conexion.execute("SELECT datos, detalle FROM descartado ORDER BY id")
        return [(json.loads(datos), detalle) for datos, detalle in filas]


def procesar(cola, cliente, maximo=None):
    """Envía los pendientes en orden hasta vaciar la cola, perder la conexión o recibir DETENER.

    Ante REINTENTAR se detiene la vuelta: si no hay red, seguir probando con los demás solo
    haría esperar el tiempo límite una y otra vez, y además se respetaría peor el orden.
    """
    resumen = ResumenEnvio()
    for pendiente in cola.pendientes(maximo):
        primer_envio = pendiente.intentos == 0
        cola.marcar_intento(pendiente.id)
        respuesta = cliente.enviar(pendiente.resultado)
        resumen.ultimo_detalle = respuesta.detalle

        if respuesta.accion == LISTO and respuesta.codigo_http == 409 and primer_envio:
            # Un 409 solo es «ya estaba» si este resultado se había enviado antes. En el primer envío
            # significa que OTRA medición ya usaba ese lote, batch e id: esta no se guardó. No se
            # da por enviada: queda registrada como conflicto en la tabla descartado y se avisa.
            r = pendiente.resultado
            detalle = (f"CONFLICTO: {r['codigoLote']} {r['codigoBatch']} ya existía en el sistema antes del "
                       "primer envío (409). La medición no se guardó: otra fuente usa los mismos códigos de batch.")
            cola.descartar(pendiente, detalle)
            resumen.conflictos += 1
            resumen.ultimo_detalle = detalle
        elif respuesta.accion == LISTO:
            cola.quitar(pendiente.id)
            resumen.enviados += 1
        elif respuesta.accion == DESCARTAR:
            cola.descartar(pendiente, respuesta.detalle)
            resumen.descartados += 1
        elif respuesta.accion == REINTENTAR:
            cola.registrar_fallo(pendiente.id, respuesta.detalle)
            resumen.sin_conexion = True
            break
        elif respuesta.accion == DETENER:
            cola.registrar_fallo(pendiente.id, respuesta.detalle)
            resumen.detenido = True
            break
        else:  # una acción nueva que esta cola no conoce: no arriesgar el dato
            raise ValueError(f"Acción desconocida del cliente: {respuesta.accion}")

    resumen.pendientes = cola.cantidad()
    return resumen
