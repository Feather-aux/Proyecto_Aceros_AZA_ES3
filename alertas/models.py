"""Modelos del módulo de alertas.

Tablas (DER físico de ES2): severidad_alerta, alerta y parametro_sistema.
Cubre: RF-12, RF-13, RF-19 · RN-07 · CU-04 y CU-12.
"""

from django.conf import settings
from django.db import models
from django.db.models import ProtectedError, Q


class SeveridadAlerta(models.Model):
    """Catálogo de severidades de una alerta: Crítica y Advertencia (tabla propia).

    Mismo patrón que EstadoInspeccion y EstadoLote. Reemplaza las columnas `tipo` y
    `severidad` del DER, que decían lo mismo (rechazo = crítica, cercanía = advertencia).
    """

    CRITICA = "Crítica"          # inspección rechazada (CP-10)
    ADVERTENCIA = "Advertencia"  # aprobada, pero cerca del límite (CP-12)

    id = models.SmallAutoField(primary_key=True)
    nombre = models.CharField(max_length=20, unique=True)

    class Meta:
        db_table = "severidad_alerta"
        verbose_name = "severidad de alerta"
        verbose_name_plural = "severidades de alerta"
        ordering = ["id"]

    def __str__(self):
        return self.nombre


class Alerta(models.Model):
    """Aviso derivado de una inspección rechazada o cercana al límite (RF-12).

    RN-07: una alerta nunca se elimina; solo pasa a «visualizada», conservando quién
    la vio y cuándo. Está pendiente mientras `visualizada_en` esté vacío.
    """

    id = models.BigAutoField(primary_key=True)
    # Una inspección genera como máximo una alerta (OneToOne = evita duplicados).
    inspeccion = models.OneToOneField("inspecciones.Inspeccion", on_delete=models.PROTECT, related_name="alerta")
    severidad = models.ForeignKey(SeveridadAlerta, on_delete=models.PROTECT, related_name="alertas")
    mensaje = models.CharField(max_length=200)
    emitida_en = models.DateTimeField("emitida en", auto_now_add=True)
    visualizada_en = models.DateTimeField("visualizada en", null=True, blank=True)
    visualizada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
        related_name="alertas_visualizadas",
    )

    class Meta:
        db_table = "alerta"
        ordering = ["-emitida_en", "-id"]
        indexes = [
            # Índice parcial: solo las pendientes, que es lo que se consulta a cada rato (CU-04).
            models.Index(fields=["-emitida_en"], condition=Q(visualizada_en__isnull=True), name="idx_alerta_pend"),
        ]
        constraints = [
            # Quién y cuándo van juntos: no puede haber una sin la otra.
            models.CheckConstraint(
                condition=Q(visualizada_en__isnull=True, visualizada_por__isnull=True)
                | Q(visualizada_en__isnull=False, visualizada_por__isnull=False),
                name="ck_alerta_visualizacion_completa",
                violation_error_message="La visualización registra quién y cuándo, o ninguno de los dos.",
            ),
        ]

    def __str__(self):
        return f"{self.severidad.nombre} · inspección {self.inspeccion_id}"

    @property
    def visualizada(self):
        return self.visualizada_en is not None

    @property
    def critica(self):
        return self.severidad.nombre == SeveridadAlerta.CRITICA

    def delete(self, *args, **kwargs):
        raise ProtectedError("Las alertas no se eliminan (RN-07).", {self})


class ParametroSistema(models.Model):
    """Configuración editable sin tocar el código (p. ej. umbral de alerta, RF-19)."""

    clave = models.CharField(max_length=60, primary_key=True)
    valor = models.CharField(max_length=255)
    modificado_en = models.DateTimeField("modificado en", auto_now=True)
    modificado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+",
    )

    class Meta:
        db_table = "parametro_sistema"
        verbose_name = "parámetro del sistema"
        verbose_name_plural = "parámetros del sistema"

    def __str__(self):
        return f"{self.clave} = {self.valor}"
