"""«Códigos que hablan» para los batches (retroalimentación escrita de Robotic Systems, 9-12-2026).

Los batches que ya existen reciben su número dentro del lote (por orden de gatillo) y su código AZA,
calculado igual que para los nuevos (produccion/codigos.py). Los códigos de lote ya creados no cambian:
otros registros, reportes y personas los usan; los lotes nuevos nacen con el código semántico.
"""

from django.db import migrations, models

MESES = ["ENE", "FEB", "MAR", "ABR", "MAY", "JUN", "JUL", "AGO", "SEP", "OCT", "NOV", "DIC"]


def numerar_batches(apps, schema_editor):
    from django.utils import timezone

    Batch = apps.get_model("produccion", "Batch")
    lote_actual, numero = None, 0
    for batch in Batch.objects.select_related("lote").order_by("lote_id", "timestamp_gatillo", "id"):
        if batch.lote_id != lote_actual:
            lote_actual, numero = batch.lote_id, 0
        numero += 1
        local = timezone.localtime(batch.timestamp_gatillo)
        batch.numero = numero
        batch.codigo = f"{batch.lote.codigo}-B{numero:04d}-{local.day:02d}{MESES[local.month - 1]}{local:%H%M}"
        batch.save(update_fields=["numero", "codigo"])


class Migration(migrations.Migration):

    dependencies = [
        ("produccion", "0005_operador_sin_lotes_simultaneos"),
    ]

    operations = [
        migrations.AddField(model_name="batch", name="numero",
                            field=models.PositiveIntegerField(null=True, verbose_name="n.º de batch en el lote")),
        migrations.AddField(model_name="batch", name="codigo",
                            field=models.CharField(max_length=60, null=True, verbose_name="código AZA")),
        migrations.RunPython(numerar_batches, migrations.RunPython.noop),
        migrations.AlterField(model_name="batch", name="numero",
                              field=models.PositiveIntegerField(verbose_name="n.º de batch en el lote")),
        migrations.AlterField(model_name="batch", name="codigo",
                              field=models.CharField(max_length=60, unique=True, verbose_name="código AZA")),
        migrations.AddConstraint(model_name="batch",
                                 constraint=models.UniqueConstraint(fields=("lote", "numero"),
                                                                    name="uq_batch_lote_numero")),
    ]
