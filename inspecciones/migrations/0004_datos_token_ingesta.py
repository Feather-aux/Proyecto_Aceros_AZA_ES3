"""Carga los registros fijos del catálogo estado_token_ingesta."""

from django.db import migrations

# Los mismos textos que las constantes de inspecciones/models.py (EstadoTokenIngesta).
ESTADOS = ["Activo", "Revocado"]


def cargar_estados(apps, schema_editor):
    # apps.get_model entrega el modelo tal como era en este punto de la historia.
    EstadoTokenIngesta = apps.get_model("inspecciones", "EstadoTokenIngesta")
    for nombre in ESTADOS:
        EstadoTokenIngesta.objects.get_or_create(nombre=nombre)  # si ya existe, no lo duplica


def quitar_estados(apps, schema_editor):
    # Operación inversa: permite deshacer la migración.
    apps.get_model("inspecciones", "EstadoTokenIngesta").objects.filter(nombre__in=ESTADOS).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("inspecciones", "0003_token_ingesta"),
    ]

    operations = [
        migrations.RunPython(cargar_estados, quitar_estados),
    ]
