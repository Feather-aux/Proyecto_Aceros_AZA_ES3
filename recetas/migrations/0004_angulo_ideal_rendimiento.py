"""Retroalimentación escrita de Robotic Systems (9-12-2026): la receta define el ángulo ideal de salida y el
rendimiento de la palanquilla (km de alambrón por palanquilla).

Las recetas que ya existen toman como ángulo ideal el centro de su rango; el rendimiento queda vacío hasta que
el Administrador lo registre (no se inventa un valor).
"""

from decimal import ROUND_HALF_UP, Decimal

import django.db.models.expressions
from django.db import migrations, models


def angulo_ideal_al_centro(apps, schema_editor):
    Receta = apps.get_model("recetas", "Receta")
    for receta in Receta.objects.filter(angulo_ideal__isnull=True):
        receta.angulo_ideal = ((receta.limite_min + receta.limite_max) / 2).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP)
        receta.save(update_fields=["angulo_ideal"])


class Migration(migrations.Migration):

    dependencies = [
        ("recetas", "0003_limite_menor_que_360"),
    ]

    operations = [
        migrations.AddField(
            model_name="receta",
            name="angulo_ideal",
            field=models.DecimalField(decimal_places=2, max_digits=6, null=True, blank=True,
                                      verbose_name="ángulo ideal de salida (°)"),
        ),
        migrations.RunPython(angulo_ideal_al_centro, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="receta",
            name="angulo_ideal",
            field=models.DecimalField(decimal_places=2, max_digits=6, blank=True,
                                      verbose_name="ángulo ideal de salida (°)"),
        ),
        migrations.AddField(
            model_name="receta",
            name="rendimiento_km",
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=6, null=True,
                                      verbose_name="rendimiento (km de alambrón por palanquilla)"),
        ),
        migrations.AddConstraint(
            model_name="receta",
            constraint=models.CheckConstraint(
                condition=models.Q(("angulo_ideal__gte", django.db.models.expressions.F("limite_min")),
                                   ("angulo_ideal__lte", django.db.models.expressions.F("limite_max"))),
                name="ck_receta_angulo_ideal",
                violation_error_message="El ángulo ideal debe estar entre el límite mínimo y el máximo.",
            ),
        ),
        migrations.AddConstraint(
            model_name="receta",
            constraint=models.CheckConstraint(
                condition=models.Q(("rendimiento_km__isnull", True), ("rendimiento_km__gt", 0), _connector="OR"),
                name="ck_receta_rendimiento_positivo",
                violation_error_message="El rendimiento debe ser mayor que 0.",
            ),
        ),
    ]
