"""Modelos del módulo inspecciones (módulo 6 del Plan ES3, Tomás).

Tablas en este paso: estado_inspeccion.
Cubre: RF-08 · RF-13 · RN-04 · CU-13.

El modelo Inspeccion se agrega en un paso posterior, cuando los modelos de
Receta, Lote y Batch (de Gustavo) estén en main: el plan no permite crear una
clave foránea hacia una app que todavía no está en main.
"""

from django.db import models


class EstadoInspeccion(models.Model):
    """Catálogo de estados de una inspección: Aprobado, Rechazado y Sin receta.

    Sigue el mismo patrón que Rol y EstadoUsuario: los estados son registros de
    una tabla (cargados por la migración 0002_datos_iniciales) y las constantes
    evitan escribir el texto "a mano" en el resto del código.
    """

    APROBADO = "Aprobado"
    RECHAZADO = "Rechazado"
    SIN_RECETA = "Sin receta"  # RN-04: el estado nunca queda vacío

    id = models.SmallAutoField(primary_key=True)
    nombre = models.CharField(max_length=20, unique=True)

    class Meta:
        db_table = "estado_inspeccion"
        verbose_name = "estado de inspección"
        verbose_name_plural = "estados de inspección"
        ordering = ["id"]

    def __str__(self):
        return self.nombre
