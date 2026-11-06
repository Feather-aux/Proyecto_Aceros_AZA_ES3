"""PUNTO ÚNICO DE ACOPLE con los modelos de otros módulos.

Esta app no define modelos: lee Inspeccion, Lote y Receta. Hoy vienen de la app
provisoria; cuando existan los reales, solo cambia este import.
"""

# CAMBIAR cuando existan los modelos reales, p. ej.:
#   from inspecciones.models import Inspeccion
#   from produccion.models import Lote
#   from recetas.models import Receta
from provisorio.models import Inspeccion, Lote, Receta  # noqa: F401
