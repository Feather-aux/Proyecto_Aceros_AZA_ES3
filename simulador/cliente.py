"""Cliente HTTP del simulador: envía un resultado a la API de ingesta (módulo 7, K-7).

Envía POST /api/v1/inspecciones con el token y decide qué hacer según la respuesta,
siguiendo la tabla «Qué hacer en el cliente» de docs/api_ingesta.md:

    201 Created                  LISTO        la inspección quedó registrada
    409 Conflict                 LISTO        ya estaba registrada (reintento de algo que llegó)
    400 y otros 4xx              DESCARTAR    dato inválido: reintentar no lo arregla
    401 / 403 / 404 / 405        DETENER      token o URL mal configurados: no tiene sentido seguir
    408 / 429 / 5xx / sin red    REINTENTAR   falla pasajera: el resultado va a la cola (RNF-12)

Solo usa la biblioteca estándar (urllib, json): el simulador no depende de Django.
"""

import json
import urllib.error
import urllib.request
from dataclasses import dataclass

RUTA_INGESTA = "/api/v1/inspecciones"

# Qué hacer con el resultado después de intentar enviarlo.
LISTO = "listo"
DESCARTAR = "descartar"
DETENER = "detener"
REINTENTAR = "reintentar"

CODIGOS_DETENER = {401, 403, 404, 405}
CODIGOS_REINTENTAR = {408, 429}


@dataclass(frozen=True)
class RespuestaEnvio:
    """Resultado de un intento de envío."""

    accion: str                 # LISTO, DESCARTAR, DETENER o REINTENTAR
    codigo_http: int | None     # None si no hubo respuesta (sin red, tiempo agotado)
    cuerpo: dict | None         # JSON de la respuesta, si lo hubo
    detalle: str                # texto corto para el registro del simulador

    @property
    def listo(self):
        return self.accion == LISTO


def clasificar(codigo_http):
    """Decide la acción según el código HTTP (función pura, se prueba sola)."""
    if codigo_http in (201, 409):
        return LISTO
    if codigo_http in CODIGOS_DETENER:
        return DETENER
    if codigo_http in CODIGOS_REINTENTAR or codigo_http >= 500:
        return REINTENTAR
    if 400 <= codigo_http < 500:
        return DESCARTAR
    # 2xx distinto de 201 o 3xx: la API no responde así; mejor no darlo por guardado.
    return REINTENTAR


def _leer_json(datos):
    try:
        cuerpo = json.loads(datos.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    return cuerpo if isinstance(cuerpo, dict) else None


class ClienteIngesta:
    """Envía resultados a una instalación del sistema (local o Azure)."""

    def __init__(self, url_base, token, tiempo_espera=5.0):
        if not token or not token.strip():
            raise ValueError("Falta el token de ingesta (python manage.py crear_token_ingesta).")
        if not url_base.startswith(("http://", "https://")):
            raise ValueError("La URL base debe empezar con http:// o https://")
        self.url = url_base.rstrip("/") + RUTA_INGESTA
        self._token = token.strip()
        self.tiempo_espera = tiempo_espera

    def __repr__(self):
        # Nunca mostrar el token en registros ni mensajes de error.
        return f"ClienteIngesta({self.url!r})"

    def enviar(self, resultado):
        """Envía un resultado (dict del generador) y devuelve una RespuestaEnvio. No lanza errores de red."""
        peticion = urllib.request.Request(
            self.url,
            data=json.dumps(resultado).encode("utf-8"),
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Authorization": f"Token {self._token}",
            },
        )
        try:
            # bandit B310 teme URL file://. __init__ ya exige que empiece con http:// o https://.
            with urllib.request.urlopen(peticion, timeout=self.tiempo_espera) as respuesta:  # nosec B310
                codigo, datos = respuesta.status, respuesta.read()
        except urllib.error.HTTPError as error:
            # urllib lanza HTTPError para 4xx y 5xx: igual es una respuesta de la API.
            codigo, datos = error.code, error.read()
        except OSError as error:
            # URLError, TimeoutError y ConnectionError son todos OSError: sin red, servidor apagado o
            # tiempo agotado. No se sabe si llegó, así que se reintenta (RNF-12); el 409 evita duplicar.
            motivo = getattr(error, "reason", error)
            return RespuestaEnvio(REINTENTAR, None, None, f"Sin respuesta: {motivo}")

        cuerpo = _leer_json(datos)
        accion = clasificar(codigo)
        return RespuestaEnvio(accion, codigo, cuerpo, self._describir(codigo, cuerpo))

    @staticmethod
    def _describir(codigo, cuerpo):
        if cuerpo is None:
            return f"HTTP {codigo}"
        if codigo == 201:
            return f"HTTP 201 · inspección {cuerpo.get('id')} {cuerpo.get('estado', '')}".rstrip()
        if codigo == 409:
            return f"HTTP 409 · ya registrada como {cuerpo.get('idExistente')}"
        if "detail" in cuerpo:
            return f"HTTP {codigo} · {cuerpo['detail']}"
        return f"HTTP {codigo} · {json.dumps(cuerpo, ensure_ascii=False)}"
