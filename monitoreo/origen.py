"""PUNTO ÚNICO DE ACOPLE con los modelos de otros módulos.

Esta app no define modelos: lee Inspeccion, Lote y Receta. Hoy vienen de la app
provisoria; cuando existan los reales, solo cambia este import.
"""

# CAMBIAR cuando existan los modelos reales, p. ej.:
#   from inspecciones.models import Inspeccion
#   from produccion.models import Lote
#   from recetas.models import Receta
from inspecciones.models import EstadoInspeccion, Inspeccion  # noqa: F401
from produccion.models import EstadoLote, Lote  # noqa: F401
from recetas.models import Receta  # noqa: F401
