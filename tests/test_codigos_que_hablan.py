"""«Códigos que hablan» (retroalimentación escrita de Robotic Systems, 9-12-2026).

Lote:  {RECETA}-{AAAAMMDD}-{NN}         → R06-20261209-01
Batch: {LOTE}-B{NNNN}-{DD}{MES}{HHMM}   → R06-20261209-01-B0007-10DIC1432
"""

from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from django.utils import timezone

from inspecciones.servicios_ingesta import registrar_inspeccion
from produccion import gestion
from produccion.codigos import codigo_de_batch, codigo_de_lote, parte_de_receta
from produccion.models import Batch, Lote
from recetas.models import Receta
from usuarios.models import Usuario

pytestmark = pytest.mark.django_db

SANTIAGO = ZoneInfo("America/Santiago")


def receta(codigo="R-06"):
    return Receta.objects.create(codigo=codigo, espesor_mm=6, materialidad="SAE 1008",
                                 limite_min=Decimal(170), limite_max=Decimal(190))


@pytest.fixture
def admin():
    return Usuario.objects.create_superuser("gustavo@aza.cl", "Zx9qLm2vTb", nombre_completo="Gustavo Quezada")


# ---------- Reglas ----------

@pytest.mark.parametrize("codigo, parte", [("R-06", "R06"), ("r 08/b", "R08B"), ("ALAMBRON-ESPECIAL-12", "ALAMBRON")])
def test_la_receta_entra_al_codigo_sin_simbolos_y_corta(codigo, parte):
    assert parte_de_receta(Receta(codigo=codigo)) == parte


def test_el_lote_lleva_receta_fecha_y_correlativo_del_dia():
    r06 = receta()
    dia = datetime(2026, 12, 9, 23, 30, tzinfo=SANTIAGO)
    usados = {"R06-20261209-01", "R06-20261209-02"}
    assert codigo_de_lote(r06, dia, existe=usados.__contains__) == "R06-20261209-03"
    assert codigo_de_lote(r06, datetime(2026, 12, 10, 0, 5, tzinfo=SANTIAGO), existe=usados.__contains__) \
        == "R06-20261210-01"


def test_la_fecha_es_la_de_santiago_no_la_de_utc():
    # 02:00 UTC del 10-12 son las 23:00 del 9-12 en Santiago.
    assert "-20261209-" in codigo_de_lote(receta(), datetime(2026, 12, 10, 2, 0, tzinfo=ZoneInfo("UTC")),
                                          existe=lambda _: False)


def test_el_batch_lleva_lote_numero_dia_y_hora():
    gatillo = datetime(2026, 12, 10, 14, 32, 59, tzinfo=SANTIAGO)
    assert codigo_de_batch("R06-20261209-01", 7, gatillo) == "R06-20261209-01-B0007-10DIC1432"


# ---------- Lotes ----------

def test_sin_codigo_el_lote_nace_con_codigo_que_habla(admin):
    lote = gestion.crear_lote("", receta(), None, por=admin)
    assert lote.codigo == f"R06-{timezone.localdate():%Y%m%d}-01"
    assert gestion.crear_lote("", lote.receta, None, por=admin).codigo.endswith("-02")


def test_el_formulario_deja_el_codigo_vacio_para_generarlo(client, admin):
    r06 = receta()
    client.force_login(admin)
    respuesta = client.post("/lotes/nuevo/", {"codigo": "", "receta": r06.pk, "usuario": ""}, follow=True)
    assert respuesta.status_code == 200
    assert Lote.objects.get().codigo.startswith("R06-")


def test_un_codigo_escrito_a_mano_se_respeta(client, admin):
    r06 = receta()
    client.force_login(admin)
    client.post("/lotes/nuevo/", {"codigo": "l-especial", "receta": r06.pk, "usuario": ""})
    assert Lote.objects.get().codigo == "L-ESPECIAL"


# ---------- Batches ----------

def medir(lote, batch, minuto, n):
    return registrar_inspeccion(codigo_lote=lote.codigo, codigo_batch=batch, id_externo=f"I-{n}",
                                angulo_grados=Decimal("180"),
                                capturada_en=datetime(2026, 12, 10, 14, minuto, tzinfo=SANTIAGO)).inspeccion


def test_cada_batch_nuevo_toma_el_numero_siguiente_del_lote(admin):
    lote = gestion.crear_lote("", receta(), None, por=admin)
    primero = medir(lote, "B-000101", 30, 1).batch
    segundo = medir(lote, "B-000102", 32, 2).batch
    reintento = medir(lote, "B-000101", 33, 3).batch                     # mismo batch de la cámara

    assert (primero.numero, segundo.numero) == (1, 2)
    assert reintento.pk == primero.pk
    assert segundo.codigo == f"{lote.codigo}-B0002-10DIC1432"
    assert segundo.codigo_externo == "B-000102"                          # el de la cámara se conserva


def test_la_numeracion_es_por_lote(admin):
    r06 = receta()
    uno, dos = gestion.crear_lote("", r06, None, por=admin), gestion.crear_lote("", r06, None, por=admin)
    medir(uno, "B-1", 30, 1)
    assert medir(dos, "B-1", 31, 2).batch.numero == 1


def test_la_base_no_admite_dos_batches_con_el_mismo_numero_en_un_lote(admin):
    from django.db import IntegrityError

    lote = gestion.crear_lote("", receta(), None, por=admin)
    batch = medir(lote, "B-1", 30, 1).batch
    with pytest.raises(IntegrityError):
        Batch.objects.create(lote=lote, codigo_externo="B-2", timestamp_gatillo=batch.timestamp_gatillo,
                             numero=1, codigo="otro")


# ---------- Pantallas y reportes ----------

def test_el_monitoreo_y_el_csv_muestran_el_codigo_que_habla(client, admin):
    lote = gestion.crear_lote("", receta(), None, por=admin)
    inspeccion = medir(lote, "B-1", 30, 1)
    client.force_login(admin)

    assert client.get("/monitoreo/ultimo/").json()["codigo_batch"] == inspeccion.batch.codigo
    assert inspeccion.batch.codigo in client.get("/monitoreo/").content.decode()
    csv = client.get("/reportes/exportar/csv/").content.decode("utf-8-sig")
    assert "Código del batch (AZA)" in csv and inspeccion.batch.codigo in csv
