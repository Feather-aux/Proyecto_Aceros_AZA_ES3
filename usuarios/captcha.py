"""CAPTCHA propio del inicio de sesión (retroalimentación escrita de Robotic Systems, 9-12-2026).

Se pide solo cuando una IP acumula varios intentos fallidos (PoliticaAcceso.captcha_tras), para no molestar
a quien entra bien. Es una suma o resta simple dibujada en una imagen con ruido: un script que solo lee el
HTML no la ve. Se resuelve en el servidor, sin servicios de terceros (no depende de internet en la planta
ni envía datos de las personas a otra empresa). La respuesta queda en la sesión y sirve una sola vez.
"""

import io
import secrets
import time

from django.http import HttpResponse
from django.views.decorators.cache import never_cache
from PIL import Image, ImageDraw, ImageFont

CLAVE_SESION = "captcha_login"
VIGENCIA_SEGUNDOS = 300
ANCHO, ALTO = 220, 64
_azar = secrets.SystemRandom()


def nuevo_desafio(request):
    """Crea una operación nueva, guarda su resultado en la sesión y devuelve el texto a dibujar."""
    a, b = _azar.randint(2, 19), _azar.randint(1, 9)
    if _azar.random() < 0.5:
        texto, resultado = f"{a} + {b}", a + b
    else:
        a = max(a, b + 1)
        texto, resultado = f"{a} - {b}", a - b
    request.session[CLAVE_SESION] = {"resultado": resultado, "creado": time.time()}
    return texto


def verificar(request, respuesta):
    """True si la respuesta es correcta y el desafío sigue vigente. Lo consume siempre (un solo intento)."""
    desafio = request.session.pop(CLAVE_SESION, None)
    if not desafio or time.time() - desafio["creado"] > VIGENCIA_SEGUNDOS:
        return False
    try:
        return int(str(respuesta).strip()) == desafio["resultado"]
    except ValueError:
        return False


def dibujar(texto):
    """PNG con la operación: cada carácter con altura y color distintos, más líneas y puntos de ruido."""
    imagen = Image.new("RGB", (ANCHO, ALTO), (243, 247, 244))
    lapiz = ImageDraw.Draw(imagen)
    for _ in range(6):
        lapiz.line([(_azar.randint(0, ANCHO), _azar.randint(0, ALTO)) for _ in range(2)],
                   fill=(_azar.randint(120, 200), _azar.randint(120, 200), _azar.randint(120, 200)), width=2)
    fuente = ImageFont.load_default(size=34)
    x = 18
    for caracter in f"{texto} = ?":
        lapiz.text((x, _azar.randint(6, 20)), caracter, font=fuente,
                   fill=(_azar.randint(10, 70), _azar.randint(40, 90), _azar.randint(30, 70)))
        x += 14 if caracter == " " else 22
    for _ in range(180):
        lapiz.point((_azar.randint(0, ANCHO - 1), _azar.randint(0, ALTO - 1)), fill=(90, 110, 100))
    salida = io.BytesIO()
    imagen.save(salida, format="PNG")
    return salida.getvalue()


@never_cache
def imagen_captcha(request):
    """Cada vez que se pide la imagen hay una operación nueva (sirve también para «Otra imagen»)."""
    return HttpResponse(dibujar(nuevo_desafio(request)), content_type="image/png")
