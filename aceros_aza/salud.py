"""Ruta de salud: ¿la aplicación responde y llega a la base de datos? (Hoja de ruta M0 · RNF-11)

Azure y el workflow de despliegue la consultan (Health check). Si responde algo distinto de 200 a 299
varias veces seguidas, Azure da la instancia por enferma, deja de enviarle usuarios y la reinicia.
Por eso responde 200 solo si la base de datos contesta, y 503 si no.

Es pública (Azure no inicia sesión) y por eso no entrega ningún detalle interno: el motivo de una
falla va al log del servidor, no a la respuesta (ES2 §6.4).
"""

import logging

from django.db import DatabaseError, connection
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

logger = logging.getLogger(__name__)


@never_cache   # cada consulta debe llegar de verdad a la aplicación, no a una copia guardada
@require_safe  # solo GET y HEAD: consultar la salud no cambia nada
def salud(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except DatabaseError:
        logger.exception("Salud: la base de datos no responde")
        return JsonResponse({"estado": "error", "base_de_datos": "sin conexión"}, status=503)
    return JsonResponse({"estado": "ok", "base_de_datos": "ok"})
