"""Modelos del módulo de alertas.

Tablas (DER físico de ES2): severidad_alerta, alerta y parametro_sistema.
Cubre: RF-12, RF-13, RF-19 · RN-07 · CU-04 y CU-12.
"""

from django.conf import settings
from django.db import connections, models, transaction
from django.db.models import ProtectedError, Q

# RN-07: lo único que cambia en una alerta es quién la vio y cuándo.
CAMPOS_VISUALIZACION = frozenset({"visualizada_en", "visualizada_por", "visualizada_por_id"})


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


class AlertaInmutable(Exception):
    """Se intentó cambiar algo de una alerta que no es su visualización (RN-07)."""


class AlertaQuerySet(models.QuerySet):
    """Consultas de alertas que respetan RN-07 también en operaciones masivas.

    `Alerta.delete()` solo protege a una alerta a la vez; `Alerta.objects.filter(...).delete()`
    o `.update(...)` pasarían por fuera. Este QuerySet cierra esa puerta.
    """

    def delete(self):
        raise ProtectedError("Las alertas no se eliminan (RN-07).", self)

    def update(self, **campos):
        ajenos = set(campos) - CAMPOS_VISUALIZACION
        if ajenos:
            raise AlertaInmutable(f"Una alerta solo cambia su visualización (RN-07); no: {', '.join(sorted(ajenos))}.")
        return super().update(**campos)

    def borrar_datos_de_demostracion(self):
        """Única vía para borrar alertas. Solo la usa `generar_datos_demo --borrar` con datos DEMOSIM-.

        Abre el permiso del trigger (variable de sesión `aza.permitir_borrar_alertas`) solo
        durante este borrado y lo vuelve a cerrar. Debe ir dentro de una transacción.
        """
        if not transaction.get_connection(self.db).in_atomic_block:
            raise AlertaInmutable("El borrado de alertas de demostración debe ir dentro de transaction.atomic().")
        with connections[self.db].cursor() as cursor:
            cursor.execute("SELECT set_config('aza.permitir_borrar_alertas', 'si', true)")
            try:
                return super().delete()
            finally:
                cursor.execute("SELECT set_config('aza.permitir_borrar_alertas', '', true)")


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

    objects = AlertaQuerySet.as_manager()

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

    def save(self, *args, **kwargs):
        # Crear sí; después, guardar solo los campos de visualización (RN-07).
        if not self._state.adding:
            campos = kwargs.get("update_fields")
            if campos is None or not set(campos) <= CAMPOS_VISUALIZACION:
                raise AlertaInmutable("Una alerta guardada solo puede cambiar su visualización (RN-07).")
        super().save(*args, **kwargs)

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
