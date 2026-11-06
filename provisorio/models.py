"""MODELOS PROVISORIOS: reemplazan Receta, Lote, Batch e Inspeccion mientras los
módulos de Tomás y Gustavo no estén en el repositorio.

NO deben llegar a `main`. Los nombres de campos siguen el DER de la ES2, para que
el cambio por los modelos reales sea mínimo (ver LEEME_MODULOS.md).
"""

from django.db import models

from alertas.reglas import APROBADO, RECHAZADO, SIN_RECETA


class Receta(models.Model):
    codigo = models.CharField(max_length=40, unique=True)
    nombre = models.CharField(max_length=100)
    limite_min = models.DecimalField(max_digits=5, decimal_places=2)
    limite_max = models.DecimalField(max_digits=5, decimal_places=2)

    class Meta:
        db_table = "prov_receta"

    def __str__(self):
        return f"{self.codigo} · {self.nombre}"


class Lote(models.Model):
    class Estado(models.TextChoices):
        ABIERTO = "ABIERTO", "Abierto"
        CERRADO = "CERRADO", "Cerrado"

    codigo = models.CharField(max_length=40, unique=True)
    receta = models.ForeignKey(Receta, on_delete=models.PROTECT, related_name="lotes")
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.ABIERTO)

    class Meta:
        db_table = "prov_lote"

    def __str__(self):
        return self.codigo


class Batch(models.Model):
    lote = models.ForeignKey(Lote, on_delete=models.PROTECT, related_name="batches")
    codigo_externo = models.CharField(max_length=40)

    class Meta:
        db_table = "prov_batch"
        constraints = [
            models.UniqueConstraint(fields=["lote", "codigo_externo"], name="uq_prov_batch")
        ]

    def __str__(self):
        return self.codigo_externo


class Inspeccion(models.Model):
    class Estado(models.TextChoices):
        APROBADO = APROBADO, "Aprobado"
        RECHAZADO = RECHAZADO, "Rechazado"
        SIN_RECETA = SIN_RECETA, "Sin Receta"

    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="inspecciones")
    id_externo = models.CharField(max_length=40)
    receta = models.ForeignKey(
        Receta, on_delete=models.PROTECT, null=True, blank=True, related_name="inspecciones"
    )
    angulo = models.DecimalField(max_digits=5, decimal_places=2)
    estado = models.CharField(max_length=12, choices=Estado.choices)
    capturada_en = models.DateTimeField()
    limite_min_aplicado = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    limite_max_aplicado = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    umbral_aplicado = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)

    class Meta:
        db_table = "prov_inspeccion"
        constraints = [
            models.UniqueConstraint(fields=["batch", "id_externo"], name="uq_prov_inspeccion")
        ]

    def __str__(self):
        return f"{self.batch} · {self.angulo}°"
