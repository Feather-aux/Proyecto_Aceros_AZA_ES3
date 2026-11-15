"""RN-07 en la base de datos: un trigger protege la tabla alerta.

- DELETE: se rechaza siempre. Única excepción: el comando de demostración, que abre el
  permiso con la variable de sesión aza.permitir_borrar_alertas solo mientras borra
  sus datos DEMOSIM- (ver AlertaQuerySet.borrar_datos_de_demostracion).
- UPDATE: solo se permite marcarla como visualizada, y una sola vez: la alerta debe
  estar pendiente y el resto de las columnas no puede cambiar.

Mismo patrón que auditoria/0003 (RN-08). Solo se crea en PostgreSQL (ES2 §3).
"""

from django.db import migrations

CREAR = """
CREATE OR REPLACE FUNCTION alerta_inmutable() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF current_setting('aza.permitir_borrar_alertas', true) = 'si' THEN
            RETURN OLD;
        END IF;
        RAISE EXCEPTION 'Las alertas no se eliminan (RN-07)';
    END IF;

    IF OLD.visualizada_en IS NULL
       AND (NEW.id, NEW.inspeccion_id, NEW.severidad_id, NEW.mensaje, NEW.emitida_en)
           IS NOT DISTINCT FROM
           (OLD.id, OLD.inspeccion_id, OLD.severidad_id, OLD.mensaje, OLD.emitida_en) THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'Una alerta solo puede marcarse como visualizada, y una sola vez (RN-07)';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_alerta_inmutable
    BEFORE UPDATE OR DELETE ON alerta
    FOR EACH ROW EXECUTE FUNCTION alerta_inmutable();
"""

QUITAR = """
DROP TRIGGER IF EXISTS trg_alerta_inmutable ON alerta;
DROP FUNCTION IF EXISTS alerta_inmutable();
"""


def crear_trigger(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(CREAR)


def quitar_trigger(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(QUITAR)


class Migration(migrations.Migration):

    dependencies = [
        ("alertas", "0002_datos_iniciales"),
    ]

    operations = [
        migrations.RunPython(crear_trigger, quitar_trigger),
    ]
