"""RN-07: una alerta nunca se elimina y solo cambia al marcarse como visualizada.

Se prueba en tres capas, de la más cercana al programador a la más profunda:
- el modelo (`alerta.save()` y `alerta.delete()`);
- el QuerySet (`Alerta.objects.filter(...).update()` y `.delete()`);
- el trigger de PostgreSQL, con SQL escrito a mano que pasa por fuera de Django.
"""

import pytest
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.db.models import ProtectedError
from django.utils import timezone

from alertas.models import Alerta, AlertaInmutable, SeveridadAlerta
from alertas.servicios import AlertaService
from inspecciones.models import Inspeccion
from tests.datos_monitoreo import crear_inspeccion, crear_lote, crear_usuario

pytestmark = pytest.mark.django_db


@pytest.fixture
def alerta():
    return crear_inspeccion(crear_lote()[1], 195).alerta  # 195° está fuera de 170–190: crítica


def sql(consulta, *parametros):
    """Ejecuta SQL directo dentro de un savepoint, para que el error no rompa la prueba."""
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(consulta, parametros)


# ---------- Modelo y QuerySet ----------

def test_el_queryset_no_elimina_alertas(alerta):
    with pytest.raises(ProtectedError):
        Alerta.objects.filter(pk=alerta.pk).delete()
    assert Alerta.objects.filter(pk=alerta.pk).exists()


def test_el_queryset_solo_actualiza_la_visualizacion(alerta):
    with pytest.raises(AlertaInmutable, match="mensaje"):
        Alerta.objects.filter(pk=alerta.pk).update(mensaje="otro")
    assert Alerta.objects.get(pk=alerta.pk).mensaje == alerta.mensaje


def test_guardar_una_alerta_existente_no_cambia_sus_datos(alerta):
    alerta.mensaje = "otro"
    with pytest.raises(AlertaInmutable):
        alerta.save()
    assert Alerta.objects.get(pk=alerta.pk).mensaje != "otro"


def test_guardar_solo_la_visualizacion_si_se_permite(alerta):
    alerta.visualizada_en, alerta.visualizada_por = timezone.now(), crear_usuario("Operador")
    alerta.save(update_fields=["visualizada_en", "visualizada_por"])
    assert Alerta.objects.get(pk=alerta.pk).visualizada


# ---------- Trigger de PostgreSQL (SQL por fuera de Django) ----------

def test_el_trigger_rechaza_un_delete_directo(alerta):
    with pytest.raises(DatabaseError, match="RN-07"):
        sql("DELETE FROM alerta WHERE id = %s", alerta.pk)
    assert Alerta.objects.filter(pk=alerta.pk).exists()


def test_el_trigger_rechaza_cambiar_el_mensaje(alerta):
    with pytest.raises(DatabaseError, match="RN-07"):
        sql("UPDATE alerta SET mensaje = 'otro' WHERE id = %s", alerta.pk)


def test_el_trigger_rechaza_cambiar_la_severidad(alerta):
    advertencia = SeveridadAlerta.objects.get(nombre=SeveridadAlerta.ADVERTENCIA)
    with pytest.raises(DatabaseError, match="RN-07"):
        sql("UPDATE alerta SET severidad_id = %s WHERE id = %s", advertencia.pk, alerta.pk)


def test_el_trigger_no_deja_cambiar_una_visualizacion_ya_registrada(alerta):
    """Quien la vio primero queda registrado para siempre (RN-07)."""
    AlertaService.visualizar(alerta, crear_usuario("Operador"))
    otro = crear_usuario("Supervisor")
    with pytest.raises(DatabaseError, match="RN-07"):
        sql("UPDATE alerta SET visualizada_por_id = %s WHERE id = %s", otro.pk, alerta.pk)


def test_el_trigger_deja_marcar_una_alerta_pendiente(alerta):
    """El camino normal (CU-04) sigue funcionando con el trigger puesto."""
    operador = crear_usuario("Operador")
    sql("UPDATE alerta SET visualizada_en = now(), visualizada_por_id = %s WHERE id = %s", operador.pk, alerta.pk)
    assert Alerta.objects.get(pk=alerta.pk).visualizada_por == operador


def test_el_permiso_de_borrado_no_queda_abierto(alerta):
    """Después del borrado de demostración, el trigger vuelve a rechazar el DELETE."""
    with transaction.atomic():
        Alerta.objects.none().borrar_datos_de_demostracion()
        with pytest.raises(DatabaseError, match="RN-07"):
            sql("DELETE FROM alerta WHERE id = %s", alerta.pk)


# ---------- Comando de demostración ----------

@pytest.mark.django_db(transaction=True)  # esta prueba corre sin la transacción que envuelve a las demás
def test_el_borrado_de_demostracion_exige_una_transaccion():
    """Fuera de transaction.atomic() el permiso del trigger no tendría un final claro."""
    with pytest.raises(AlertaInmutable, match="atomic"):
        Alerta.objects.none().borrar_datos_de_demostracion()


def test_cargar_datos_demo_borrar_elimina_solo_las_alertas_demo(alerta):
    call_command("cargar_datos_demo")
    demo = Alerta.objects.filter(inspeccion__batch__lote__codigo__startswith="DEMO-")
    assert demo.exists()

    call_command("cargar_datos_demo", "--borrar")  # borra y vuelve a cargar
    assert Alerta.objects.filter(pk=alerta.pk).exists()  # la alerta real sigue ahí
    assert Inspeccion.objects.filter(batch__lote__codigo__startswith="DEMO-").count() == 60
