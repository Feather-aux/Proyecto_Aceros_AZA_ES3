"""Foto sintética de la captura (retroalimentación escrita de Robotic Systems, 9-12-2026).

El dispositivo real elige, de una ráfaga de ~200 fotos, la que muestra la cabeza incandescente del alambrón
saliendo del plato del laminador. El simulador no tiene cámara: dibuja una imagen equivalente para probar la
visualización dual del monitoreo. Plato circular visto desde arriba, 0° arriba y sentido horario (como un
reloj), y la cabeza del alambrón como un punto incandescente en el ángulo medido. Lleva la marca
«SIMULADA» para que nadie la confunda con una foto real.
"""

import base64
import io
import math

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ANCHO, ALTO = 480, 360


def dibujar(angulo, minimo=None, maximo=None, batch=""):
    """JPEG (bytes) del plato con la cabeza del alambrón en `angulo` grados y, si se pasan, los límites."""
    imagen = Image.new("RGB", (ANCHO, ALTO), (14, 18, 16))
    lapiz = ImageDraw.Draw(imagen)
    cx, cy, radio = ANCHO // 2, ALTO // 2 + 8, 130

    def punto(grados, r):
        rad = math.radians(grados - 90)  # 0° arriba, sentido horario
        return cx + r * math.cos(rad), cy + r * math.sin(rad)

    # Plato del laminador.
    lapiz.ellipse([cx - radio, cy - radio, cx + radio, cy + radio], outline=(90, 96, 92), width=10)
    lapiz.ellipse([cx - 18, cy - 18, cx + 18, cy + 18], fill=(60, 64, 62))
    # Zona aceptada de la receta, como un arco tenue.
    if minimo is not None and maximo is not None:
        caja = [cx - radio - 16, cy - radio - 16, cx + radio + 16, cy + radio + 16]
        lapiz.arc(caja, float(minimo) - 90, float(maximo) - 90, fill=(37, 106, 55), width=6)

    # Cabeza incandescente del alambrón: resplandor difuso + núcleo brillante + estela.
    resplandor = Image.new("RGB", (ANCHO, ALTO), (0, 0, 0))
    brillo = ImageDraw.Draw(resplandor)
    x, y = punto(float(angulo), radio)
    brillo.ellipse([x - 30, y - 30, x + 30, y + 30], fill=(255, 120, 20))
    imagen = Image.composite(Image.blend(imagen, resplandor.filter(ImageFilter.GaussianBlur(14)), 0.55),
                             imagen, resplandor.convert("L").point(lambda v: 255 if v else 0)
                             .filter(ImageFilter.GaussianBlur(14)))
    lapiz = ImageDraw.Draw(imagen)
    for paso in range(1, 18):  # estela del alambrón que viene girando
        ex, ey = punto(float(angulo) - paso * 3, radio)
        tono = max(40, 230 - paso * 11)
        lapiz.ellipse([ex - 4, ey - 4, ex + 4, ey + 4], fill=(tono, tono // 3, 0))
    lapiz.ellipse([x - 9, y - 9, x + 9, y + 9], fill=(255, 236, 170))

    fuente = ImageFont.load_default(size=16)
    lapiz.text((12, 10), f"{batch}  {float(angulo):.2f}°", font=fuente, fill=(230, 230, 230))
    lapiz.text((ANCHO - 108, ALTO - 26), "SIMULADA", font=fuente, fill=(200, 160, 60))

    salida = io.BytesIO()
    imagen.save(salida, format="JPEG", quality=72)
    return salida.getvalue()


def en_base64(angulo, minimo=None, maximo=None, batch=""):
    """La imagen lista para el campo imagenBase64 de la API."""
    return base64.b64encode(dibujar(angulo, minimo, maximo, batch)).decode("ascii")
