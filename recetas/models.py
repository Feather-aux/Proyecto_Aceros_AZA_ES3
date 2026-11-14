"""Modelos del módulo de recetas.

Tablas (DER físico): estado_receta y receta.
Cubre: RF-09 · RN-01 · RN-03 · CU-10 (base de datos) · CP-17.

Una receta nunca se borra: se deshabilita (RN-03). Los lotes que ya la usan
la conservan; solo se impide crear lotes nuevos con ella.
"""

from django.db import models
from django.db.models import F, Q


class EstadoReceta(models.Model):
    """Catálogo de estados de una receta: Habilitada y Deshabilitada (tabla propia)."""

    HABILITADA = "Habilitada"
    DESHABILITADA = "Deshabilitada"

    id = models.SmallAutoField(primary_key=True)
    nombre = models.CharField(max_length=20, unique=True)

    class Meta:
        db_table = "estado_receta"
        verbose_name = "estado de receta"
        verbose_name_plural = "estados de receta"
        ordering = ["id"]

    def __str__(self):
        return self.nombre


class RecetaManager(models.Manager):
    def get_queryset(self):
        # Trae el estado en la misma consulta (JOIN): receta.habilitada no hace una consulta extra.
        return super().get_queryset().select_related("estado")


class Receta(models.Model):
    """Parámetros de una producción: espesor, materialidad y límites de tolerancia angular (RF-09)."""

    id = models.BigAutoField(primary_key=True)
    codigo = models.CharField("código", max_length=30, unique=True)
    espesor_mm = models.DecimalField("espesor (mm)", max_digits=6, decimal_places=2)
    materialidad = models.CharField(max_length=60)
    # Ángulos en grados. Decimal, no float: 170.00 se guarda exacto (la inspección copia estos valores, RN-02).
    limite_min = models.DecimalField("límite mínimo (°)", max_digits=6, decimal_places=2)
    limite_max = models.DecimalField("límite máximo (°)", max_digits=6, decimal_places=2)
    # PROTECT: la base de datos impide borrar un estado que esté en uso.
    estado = models.ForeignKey(EstadoReceta, on_delete=models.PROTECT, related_name="recetas")
    modificada_en = models.DateTimeField("modificada en", auto_now=True)

    objects = RecetaManager()

    class Meta:
        db_table = "receta"
        ordering = ["codigo"]
        constraints = [
            # RN-01 en la base de datos: se cumple aunque alguien escriba sin pasar por Django.
            models.CheckConstraint(
                condition=Q(limite_min__lt=F("limite_max")),
                name="ck_receta_limites",
                violation_error_message="El límite mínimo debe ser menor que el límite máximo.",
            ),
            models.CheckConstraint(
                condition=Q(limite_min__gte=0, limite_max__lt=360),
                name="ck_receta_rango_angulo",
                violation_error_message="Los límites deben estar entre 0° y 359,99°.",
            ),
            models.CheckConstraint(
                condition=Q(espesor_mm__gt=0),
                name="ck_receta_espesor_positivo",
                violation_error_message="El espesor debe ser mayor que 0.",
            ),
        ]

    def __str__(self):
        espesor = f"{self.espesor_mm:.2f}".replace(".", ",")
        return f"{self.codigo} · {espesor} mm {self.materialidad}"

    @property
    def habilitada(self):
        """RN-03 y RN-04: solo una receta habilitada admite lotes nuevos."""
        return self.estado.nombre == EstadoReceta.HABILITADA

    def save(self, *args, **kwargs):
        # Un único lugar de normalización: "r-06 " y "R-06" son el mismo código.
        self.codigo = self.codigo.strip().upper()
        self.materialidad = " ".join(self.materialidad.split()).upper()
        if self.estado_id is None:  # por defecto, una receta nueva queda habilitada
            self.estado = EstadoReceta.objects.get(nombre=EstadoReceta.HABILITADA)
        super().save(*args, **kwargs)
