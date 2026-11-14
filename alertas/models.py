"""Modelos del módulo de alertas.

Tablas: alerta y parametro_sistema (DER físico de ES2).
Cubre: RF-12, RF-13, RF-19 · RN-07 · CU-04 y CU-12.
"""

from django.conf import settings
from django.db import models
from django.db.models import ProtectedError

# PUNTO DE ACOPLE: modelo de inspección. Hoy apunta al modelo provisorio;
# cuando exista el de Tomás cambiar a "inspecciones.Inspeccion".
INSPECCION_MODELO = "inspecciones.Inspeccion"


class Alerta(models.Model):
    """Aviso derivado de una inspección rechazada o cercana al límite (RF-12).

    RN-07: una alerta nunca se elimina; solo pasa a "visualizada", conservando
    quién la vio y cuándo.
    """

    class Severidad(models.TextChoices):
        CRITICA = "CRITICA", "Crítica"
        ADVERTENCIA = "ADVERTENCIA", "Advertencia"

    id = models.BigAutoField(primary_key=True)
    # Una inspección genera como máximo una alerta (OneToOne = evita duplicados).
    inspeccion = models.OneToOneField(
        INSPECCION_MODELO, on_delete=models.PROTECT, related_name="alerta"
    )
    severidad = models.CharField(max_length=12, choices=Severidad.choices)
    mensaje = models.CharField(max_length=200)
    creada_en = models.DateTimeField(auto_now_add=True)

    visualizada = models.BooleanField(default=False)
    visualizada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="alertas_visualizadas",
    )
    visualizada_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "alerta"
        ordering = ["-creada_en", "-id"]
        indexes = [models.Index(fields=["visualizada", "-creada_en"], name="idx_alerta_pend")]

    def __str__(self):
        return f"{self.get_severidad_display()} · inspección {self.inspeccion_id}"

    def delete(self, *args, **kwargs):
        raise ProtectedError("Las alertas no se eliminan (RN-07).", {self})


class ParametroSistema(models.Model):
    """Configuración editable sin tocar el código (p. ej. umbral de alerta, RF-19)."""

    clave = models.CharField(max_length=50, primary_key=True)
    valor = models.CharField(max_length=100)
    actualizado_en = models.DateTimeField(auto_now=True)
    actualizado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
    )

    class Meta:
        db_table = "parametro_sistema"
        verbose_name_plural = "parámetros del sistema"

    def __str__(self):
        return f"{self.clave} = {self.valor}"
