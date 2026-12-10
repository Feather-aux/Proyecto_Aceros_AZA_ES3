"""«Códigos que hablan» (retroalimentación escrita de Robotic Systems, 9-12-2026).

Robotic Systems pidió que los códigos de lote y de batch digan por sí solos la fecha, el horario, el número de
batch, la receta y el lote, para no tener que buscarlos en otra pantalla:

- Lote:  {RECETA}-{AAAAMMDD}-{NN}            p. ej. R06-20261209-01  (2.º lote de la R-06 ese día: ...-02)
- Batch: {LOTE}-B{NNNN}-{DD}{MES}{HHMM}      p. ej. R06-20261209-01-B0007-10DIC1432
                                              (7.º batch del lote, gatillado el 10 de diciembre a las 14:32)

El código que envía la cámara (codigoBatch) se conserva aparte, para la trazabilidad con el equipo.
"""

import re

from django.utils import timezone

MESES = ["ENE", "FEB", "MAR", "ABR", "MAY", "JUN", "JUL", "AGO", "SEP", "OCT", "NOV", "DIC"]
LARGO_RECETA = 8


def parte_de_receta(receta):
    """R-06 → R06; solo letras y números, máximo 8, para que el código no se alargue."""
    return re.sub(r"[^A-Z0-9]", "", receta.codigo.upper())[:LARGO_RECETA] or "SINREC"


def codigo_de_lote(receta, cuando=None, existe=None):
    """Primer código libre de la receta en ese día. `existe` permite probar sin base de datos."""
    from .models import Lote  # aquí: evita importar modelos al cargar el módulo

    existe = existe or (lambda codigo: Lote.objects.filter(codigo=codigo).exists())
    dia = timezone.localtime(cuando or timezone.now())
    prefijo = f"{parte_de_receta(receta)}-{dia:%Y%m%d}-"
    numero = 1
    while existe(f"{prefijo}{numero:02d}"):
        numero += 1
    return f"{prefijo}{numero:02d}"


def codigo_de_batch(codigo_lote, numero, gatillo):
    local = timezone.localtime(gatillo)
    return f"{codigo_lote}-B{numero:04d}-{local.day:02d}{MESES[local.month - 1]}{local:%H%M}"
