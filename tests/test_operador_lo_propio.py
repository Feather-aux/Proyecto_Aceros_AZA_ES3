"""D-16: el Operador ve solo lo suyo (hallazgo 4 de la revisión de SC-01).

ES2 §6.2 dice «Ver histórico — Operador: Sí (su turno)» y HU05 habla de «mi turno de trabajo
activo». Con SC-01 el turno de cada operador existe de verdad (AsignacionTurno), así que el
historial, el detalle y las alertas de un Operador muestran solo las inspecciones atribuidas a su
turno en curso. Supervisor y Administrador siguen viendo todo.
"""

from datetime import timedelta

import pytest
from django.utils import timezone

from alertas.models import Alerta
from produccion.models import AsignacionTurno, MotivoCierreTurno
from tests.datos_monitoreo import crear_inspeccion, crear_lote, crear_usuario

pytestmark = pytest.mark.django_db

HISTORIAL = "/monitoreo/historial/"
ALERTAS = "/alertas/"


def turno(lote, operador, inicio, fin=None):
    """Turno creado directo en la base de datos. Cerrado = entregado."""
    motivo = MotivoCierreTurno.objects.get(nombre=MotivoCierreTurno.ENTREGA) if fin else None
    return AsignacionTurno.objects.create(lote=lote, operador=operador, inicio=inicio, fin=fin,
                                          motivo_cierre=motivo, abierta_por=operador)


def inspeccion_de(asignacion, batch, *, minutos_atras):
    """Inspección crítica (195°, con alerta) atribuida al turno, como lo haría la ingesta."""
    inspeccion = crear_inspeccion(batch, 195, minutos_atras=minutos_atras)
    inspeccion.asignacion, inspeccion.operador = asignacion, asignacion.operador
    inspeccion.save(update_fields=["asignacion", "operador"])
    return inspeccion


@pytest.fixture
def planta():
    """Ana y Beto, cada uno a cargo de un lote, y una inspección de cada caso que importa."""
    ahora = timezone.now()
    ana = crear_usuario("Operador", "ana@aza.cl")
    beto = crear_usuario("Operador", "beto@aza.cl")
    lote_a, batch_a = crear_lote("L-001")
    lote_b, batch_b = crear_lote("L-002")
    turno_anterior = turno(lote_a, ana, ahora - timedelta(hours=6), ahora - timedelta(hours=4))
    turno_ana = turno(lote_a, ana, ahora - timedelta(hours=2))
    turno_beto = turno(lote_b, beto, ahora - timedelta(hours=2))
    return {
        "ana": ana,
        "beto": beto,
        "lote_a": lote_a,
        "propia": inspeccion_de(turno_ana, batch_a, minutos_atras=30),
        "de_beto": inspeccion_de(turno_beto, batch_b, minutos_atras=20),
        "turno_anterior": inspeccion_de(turno_anterior, batch_a, minutos_atras=5 * 60),
        "sin_turno": crear_inspeccion(batch_b, 195, minutos_atras=10),  # nadie a cargo
    }


def entrar(client, usuario):
    client.force_login(usuario)
    return client


def ids_historial(client):
    return {i.pk for i in client.get(HISTORIAL).context["pagina"].object_list}


def ids_alertas(client):
    return {a.inspeccion_id for a in client.get(ALERTAS).context["pagina"].object_list}


# ---------- Historial y detalle ----------

def test_el_operador_ve_en_el_historial_solo_su_turno_en_curso(client, planta):
    assert ids_historial(entrar(client, planta["ana"])) == {planta["propia"].pk}


def test_el_historial_nombra_el_lote_del_turno(client, planta):
    respuesta = entrar(client, planta["ana"]).get(HISTORIAL)
    assert "tus inspecciones del turno en curso: lote L-001" in respuesta.content.decode()


@pytest.mark.parametrize("caso", ["de_beto", "turno_anterior", "sin_turno"])
def test_el_operador_no_abre_el_detalle_de_lo_ajeno(client, planta, caso):
    respuesta = entrar(client, planta["ana"]).get(f"{HISTORIAL}{planta[caso].pk}/")
    assert respuesta.status_code == 404


def test_el_operador_abre_el_detalle_de_lo_propio(client, planta):
    assert entrar(client, planta["ana"]).get(f"{HISTORIAL}{planta['propia'].pk}/").status_code == 200


def test_sin_turno_en_curso_el_operador_no_ve_inspecciones(client, planta):
    AsignacionTurno.objects.filter(operador=planta["ana"], fin__isnull=True).update(
        fin=timezone.now(), motivo_cierre=MotivoCierreTurno.objects.get(nombre=MotivoCierreTurno.ENTREGA)
    )
    entrar(client, planta["ana"])
    assert ids_historial(client) == set()
    assert "No tienes un turno en curso" in client.get(HISTORIAL).content.decode()


@pytest.mark.parametrize("rol", ["Supervisor", "Administrador"])
def test_supervision_ve_todo_el_historial(client, planta, rol):
    todas = {planta[c].pk for c in ("propia", "de_beto", "turno_anterior", "sin_turno")}
    assert ids_historial(entrar(client, crear_usuario(rol))) == todas


# ---------- Alertas ----------

def test_el_operador_ve_solo_las_alertas_de_su_turno(client, planta):
    assert ids_alertas(entrar(client, planta["ana"])) == {planta["propia"].pk}


def test_el_operador_marca_una_alerta_de_su_turno(client, planta):
    propia = Alerta.objects.get(inspeccion=planta["propia"])
    respuesta = entrar(client, planta["ana"]).post(f"{ALERTAS}{propia.pk}/visualizar/")
    assert respuesta.status_code == 302
    propia.refresh_from_db()
    assert propia.visualizada_por == planta["ana"]


def test_el_operador_no_marca_una_alerta_ajena(client, planta):
    ajena = Alerta.objects.get(inspeccion=planta["de_beto"])
    respuesta = entrar(client, planta["ana"]).post(f"{ALERTAS}{ajena.pk}/visualizar/")
    assert respuesta.status_code == 404
    ajena.refresh_from_db()
    assert not ajena.visualizada


def test_supervision_ve_todas_las_alertas(client, planta):
    assert len(ids_alertas(entrar(client, crear_usuario("Supervisor")))) == 4


# ---------- Monitoreo en curso ----------

def test_el_operador_parte_viendo_el_lote_de_su_turno(client, planta):
    respuesta = entrar(client, planta["ana"]).get("/monitoreo/")
    assert respuesta.context["lote"] == planta["lote_a"]
    assert respuesta.context["url_datos"].endswith(f"?lote={planta['lote_a'].pk}")


def test_todos_los_lotes_sigue_disponible_para_el_operador(client, planta):
    respuesta = entrar(client, planta["ana"]).get("/monitoreo/?lote=")
    assert respuesta.context["lote"] is None
    assert respuesta.context["url_datos"].endswith("?lote=")


def test_el_enlace_al_detalle_solo_aparece_si_se_puede_abrir(client, planta):
    entrar(client, planta["ana"])
    propio = client.get(f"/monitoreo/ultimo/?lote={planta['lote_a'].pk}").json()
    ajeno = client.get("/monitoreo/ultimo/?lote=").json()  # lo último de la planta: sin turno
    assert propio["url_detalle"] == f"{HISTORIAL}{planta['propia'].pk}/"
    assert ajeno["url_detalle"] is None
