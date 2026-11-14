"""Carga el umbral de alerta preventiva inicial en parametro_sistema (RF-19).

Así el valor vigente existe en la base de datos desde la instalación y se ve en la
tabla, en vez de vivir solo en el código. AlertaService.obtener_umbral() conserva el
valor por defecto como respaldo, por si la fila llegara a faltar.
"""

from django.db import migrations

# Los mismos valores que alertas/servicios.py (CLAVE_UMBRAL) y alertas/reglas.py (UMBRAL_POR_DEFECTO).
CLAVE_UMBRAL = "umbral_alerta_grados"
UMBRAL_INICIAL = "2.00"


def cargar_umbral(apps, schema_editor):
    parametro_sistema = apps.get_model("alertas", "ParametroSistema")
    # get_or_create: si alguien ya configuró el umbral, se respeta su valor.
    parametro_sistema.objects.get_or_create(clave=CLAVE_UMBRAL, defaults={"valor": UMBRAL_INICIAL})


def quitar_umbral(apps, schema_editor):
    # Solo se quita si nadie lo ha cambiado: un valor puesto por una persona no se pierde.
    apps.get_model("alertas", "ParametroSistema").objects.filter(
        clave=CLAVE_UMBRAL, modificado_por__isnull=True,
    ).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("alertas", "0003_alerta_inmutable"),
    ]

    operations = [
        migrations.RunPython(cargar_umbral, quitar_umbral),
    ]
