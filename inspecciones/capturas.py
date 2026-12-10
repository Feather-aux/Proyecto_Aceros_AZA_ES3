"""Foto de la captura de cada inspección (retroalimentación escrita de Robotic Systems, 9-12-2026).

El dispositivo de AZA elige, de la ráfaga de cada batch, la foto que muestra la salida de la cabeza del
alambrón. Robotic Systems pidió mostrarla en la pantalla principal junto al gráfico del ángulo. La API la
recibe como campo opcional `imagenBase64` (JPEG o PNG). Aquí se valida antes de guardarla: que sea base64,
que no pase de 500 KB, que de verdad sea una imagen JPEG o PNG y que sus dimensiones sean razonables.
"""

import base64
import binascii
import io

from PIL import Image, UnidentifiedImageError

MAXIMO_BYTES = 500 * 1024
MAXIMO_LADO = 4096
FORMATOS = {"JPEG": "image/jpeg", "PNG": "image/png"}


class CapturaInvalida(ValueError):
    """La imagen no sirve; el mensaje explica por qué (se devuelve en el 400 de la API)."""


def decodificar(texto):
    """Devuelve (bytes, tipo MIME, ancho, alto) o lanza CapturaInvalida.

    Acepta el base64 solo o con el prefijo de una data URL («data:image/jpeg;base64,...»).
    """
    if "," in texto and texto.lstrip().startswith("data:"):
        texto = texto.split(",", 1)[1]
    try:
        contenido = base64.b64decode(texto.strip(), validate=True)
    except (binascii.Error, ValueError):
        raise CapturaInvalida("La imagen no está codificada en base64.") from None
    if len(contenido) > MAXIMO_BYTES:
        raise CapturaInvalida(f"La imagen pesa {len(contenido) // 1024} KB; el máximo es {MAXIMO_BYTES // 1024} KB.")
    try:
        with Image.open(io.BytesIO(contenido)) as imagen:
            formato, (ancho, alto) = imagen.format, imagen.size
            imagen.verify()  # detecta archivos truncados o que solo se disfrazan de imagen
    except (UnidentifiedImageError, OSError, SyntaxError):
        raise CapturaInvalida("El contenido no es una imagen válida.") from None
    if formato not in FORMATOS:
        raise CapturaInvalida("La imagen debe ser JPEG o PNG.")
    if ancho > MAXIMO_LADO or alto > MAXIMO_LADO:
        raise CapturaInvalida(f"La imagen mide {ancho}×{alto}; el máximo es {MAXIMO_LADO} px por lado.")
    return contenido, FORMATOS[formato], ancho, alto
