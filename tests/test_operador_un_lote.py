"""RN-09 (D-15): un operador no está a cargo de dos lotes a la vez (hallazgo 3 de la revisión de SC-01).

Se prueba en las dos capas, como el resto de las reglas del proyecto:
- la base de datos (ex_asignacion_operador_sin_solape) rechaza dos turnos cruzados de un operador;
- los servicios y el formulario lo avisan con un mensaje claro antes de llegar a la base de datos.
"""

from datetime import timedelta

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone

from produccion import asignaciones, gestion
from produccion.errores import OperacionNoPermitida
from produccion.models import AsignacionTurno, Lote, MotivoCierreTurno
from recetas.models import Receta
from usuarios.models import Rol, Usuario

pytestmark = pytest.mark.django_db


def persona(rol, nombre):
    return Usuario.objects.create_user(f"{nombre.split()[0].lower()}@aza.cl", None, nombre_completo=nombre,
                                       rol=Rol.objects.get(nombre=rol))


@pytest.fixture
def admin():
    return persona(Rol.ADMINISTRADOR, "Admin Prueba")


@pytest.fixture
def ana():
    return persona(Rol.OPERADOR, "Ana Pérez")


@pytest.fixture
def lotes():
    receta = Receta.objects.create(codigo="R-06", espesor_mm=6, materialidad="SAE 1008", limite_min=170,
                                   limite_max=190)
    hace_un_dia = timezone.now() - timedelta(days=1)
    return [Lote.objects.create(codigo=codigo, receta=receta, fecha_inicio=hace_un_dia)
            for codigo in ("L-001", "L-002")]


def turno(lote, operador, inicio, fin=None):
    """Crea el turno directo en la base de datos, sin pasar por los servicios. Cerrado = entregado."""
    motivo = MotivoCierreTurno.objects.get(nombre=MotivoCierreTurno.ENTREGA) if fin else None
    return AsignacionTurno.objects.create(lote=lote, operador=operador, inicio=inicio, fin=fin,
                                          motivo_cierre=motivo, abierta_por=operador)


# ---------- Base de datos ----------

def test_la_base_de_datos_rechaza_dos_turnos_cruzados_del_mismo_operador(ana, lotes):
    ahora = timezone.now()
    turno(lotes[0], ana, ahora - timedelta(hours=2))  # en curso
    with pytest.raises(IntegrityError), transaction.atomic():
        turno(lotes[1], ana, ahora - timedelta(hours=1))


def test_turnos_seguidos_del_mismo_operador_si_se_permiten(ana, lotes):
    """[inicio, fin): si un turno termina a las 10:00 y el otro empieza a las 10:00, no se cruzan."""
    a_las_diez = timezone.now() - timedelta(hours=3)
    turno(lotes[0], ana, a_las_diez - timedelta(hours=2), fin=a_las_diez)
    turno(lotes[1], ana, a_las_diez)
    assert AsignacionTurno.objects.filter(operador=ana).count() == 2


def test_dos_operadores_distintos_si_pueden_estar_a_la_vez(ana, lotes):
    ahora = timezone.now() - timedelta(hours=1)
    turno(lotes[0], ana, ahora)
    turno(lotes[1], persona(Rol.OPERADOR, "Benito Soto"), ahora)
    assert AsignacionTurno.objects.filter(fin__isnull=True).count() == 2


# ---------- Servicios ----------

def test_tomar_otro_lote_sin_entregar_el_primero_se_rechaza(ana, lotes):
    primero = asignaciones.iniciar_turno(lotes[0], ana, por=ana)
    with pytest.raises(OperacionNoPermitida, match="ya está a cargo del lote L-001"):
        asignaciones.iniciar_turno(lotes[1], ana, por=ana)
    primero.refresh_from_db()
    assert primero.fin is None                                  # el primer turno sigue igual
    assert not AsignacionTurno.objects.filter(lote=lotes[1]).exists()


def test_despues_de_entregar_si_puede_tomar_otro_lote(ana, lotes):
    primero = asignaciones.iniciar_turno(lotes[0], ana, por=ana)
    asignaciones.entregar_turno(primero, por=ana)
    segundo = asignaciones.iniciar_turno(lotes[1], ana, por=ana)
    assert segundo.fin is None


def test_no_puede_relevar_a_otro_si_ya_esta_a_cargo_de_un_lote(ana, lotes):
    benito = persona(Rol.OPERADOR, "Benito Soto")
    asignaciones.iniciar_turno(lotes[0], benito, por=benito)
    asignaciones.iniciar_turno(lotes[1], ana, por=ana)
    with pytest.raises(OperacionNoPermitida, match="L-002"):
        asignaciones.iniciar_turno(lotes[0], ana, por=ana)      # relevo de Benito en L-001
    assert asignaciones.asignacion_abierta(lotes[0]).operador == benito


def test_un_turno_retroactivo_no_puede_cruzarse_con_otro_del_operador(ana, admin, lotes):
    ahora = timezone.now()
    turno(lotes[0], ana, ahora - timedelta(hours=6), fin=ahora - timedelta(hours=2))
    with pytest.raises(OperacionNoPermitida, match="ya estaba a cargo del lote L-001"):
        asignaciones.registrar_turno_retroactivo(lotes[1], ana, ahora - timedelta(hours=3),
                                                 ahora - timedelta(hours=1), por=admin)


def test_abrir_un_lote_con_un_operador_ocupado_no_crea_el_lote(ana, admin, lotes):
    asignaciones.iniciar_turno(lotes[0], ana, por=ana)
    with pytest.raises(OperacionNoPermitida):
        gestion.crear_lote("L-003", lotes[0].receta, ana, por=admin)
    assert not Lote.objects.filter(codigo="L-003").exists()   # transaction.atomic deshizo todo


# ---------- Formulario ----------

def test_el_formulario_avisa_junto_al_operador(client, ana, admin, lotes):
    asignaciones.iniciar_turno(lotes[0], ana, por=ana)
    client.force_login(admin)
    respuesta = client.post("/lotes/nuevo/", {"codigo": "L-003", "receta": lotes[0].receta.pk, "usuario": ana.pk})
    assert respuesta.status_code == 200
    assert "ya está a cargo del lote L-001" in respuesta.context["formulario"].errors["usuario"][0]
    assert not Lote.objects.filter(codigo="L-003").exists()
