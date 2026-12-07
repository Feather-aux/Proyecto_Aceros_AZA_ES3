"""HU16 · RNF-14: agrega la acción «Consulta» al catálogo accion_auditoria.

Los indicadores por operador son datos personales de trabajadores. RNF-14 exige que cada consulta
comparativa quede en la auditoría, no solo las exportaciones (observación 11 del docente, ES3).
"""

from django.db import migrations

ACCIONES = ["Consulta"]  # el mismo texto que AccionAuditoria.CONSULTA


def cargar_acciones(apps, schema_editor):
    for nombre in ACCIONES:
        apps.get_model("auditoria", "AccionAuditoria").objects.get_or_create(nombre=nombre)


def quitar_acciones(apps, schema_editor):
    apps.get_model("auditoria", "AccionAuditoria").objects.filter(nombre__in=ACCIONES).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("auditoria", "0005_accion_exportacion"),
    ]

    operations = [
        migrations.RunPython(cargar_acciones, quitar_acciones),
    ]
