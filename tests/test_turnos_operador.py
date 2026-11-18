"""Turnos de operador y atribución de inspecciones (SC-01 · RF-21, RF-22, RF-27 · RN-09, RN-10, RN-12).

Grupos:
- Catálogos y base de datos: motivos, restricción EXCLUDE (sin solapes) y CHECK.
- Iniciar, relevar y entregar: reglas de quién puede y eventos/auditoría.
- Cierre de lote: el turno en curso termina con el lote.
- Atribución en la ingesta: hora de captura, bordes del relevo, entrega tardía, sin turno.
- Turno retroactivo: solo completa inspecciones sin operador.
"""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone

from auditoria.models import AccionAuditoria, EventoAuditoria
from inspecciones.models import Inspeccion
from inspecciones.servicios_ingesta import registrar_inspeccion
from produccion import asignaciones, gestion
from produccion.errores import OperacionNoPermitida
from produccion.models import AsignacionTurno, EventoLote, Lote, MotivoCierreTurno, TipoEventoLote
from recetas.models import Receta
from usuarios.models import EstadoUsuario, Rol, Usuario

pytestmark = pytest.mark.django_db


def persona(rol, nombre):
    email = f"{nombre.split()[0].lower()}@aza.cl"
    return Usuario.objects.create_user(email, None, nombre_completo=nombre, rol=Rol.objects.get(nombre=rol))


@pytest.fixture
def ana():
    return persona(Rol.OPERADOR, "Ana Pérez")


@pytest.fixture
def benito():
    return persona(Rol.OPERADOR, "Benito Soto")


@pytest.fixture
def supervisora():
    return persona(Rol.SUPERVISOR, "Sofía Rojas")


@pytest.fixture
def admin():
    return persona(Rol.ADMINISTRADOR, "Admin Planta")


@pytest.fixture
def hace_8h():
    return timezone.now() - timedelta(hours=8)


@pytest.fixture
def lote(hace_8h):
    receta = Receta.objects.create(codigo="R-06", espesor_mm=6, materialidad="SAE 1008",
                                   limite_min=170, limite_max=190)
    return Lote.objects.create(codigo="L-001", receta=receta, fecha_inicio=hace_8h)


def medir(lote, capturada_en, numero, angulo="180"):
    return registrar_inspeccion(
        codigo_lote=lote.codigo, codigo_batch=f"B-{numero:04}", id_externo=f"I-{numero:04}",
        angulo_grados=Decimal(angulo), capturada_en=capturada_en,
    ).inspeccion


def motivo(nombre):
    return MotivoCierreTurno.objects.get(nombre=nombre)


# ---------- Catálogos y base de datos ----------

def test_los_motivos_de_cierre_coinciden_con_las_constantes():
    assert set(MotivoCierreTurno.objects.values_list("nombre", flat=True)) == {
        MotivoCierreTurno.ENTREGA, MotivoCierreTurno.RELEVO, MotivoCierreTurno.CIERRE_LOTE,
        MotivoCierreTurno.CIERRE_SUPERVISOR, MotivoCierreTurno.RETROACTIVO,
    }


def test_la_base_de_datos_rechaza_turnos_que_se_cruzan_en_el_mismo_lote(lote, ana, benito, hace_8h):
    AsignacionTurno.objects.create(lote=lote, operador=ana, inicio=hace_8h, abierta_por=ana)  # sigue abierto
    with pytest.raises(IntegrityError), transaction.atomic():
        AsignacionTurno.objects.create(lote=lote, operador=benito, inicio=hace_8h + timedelta(hours=1),
                                       abierta_por=benito)


def test_turnos_consecutivos_no_se_cruzan(lote, ana, benito, hace_8h):
    """Borde [inicio, fin): un turno puede empezar exactamente cuando termina el anterior."""
    corte = hace_8h + timedelta(hours=4)
    AsignacionTurno.objects.create(lote=lote, operador=ana, inicio=hace_8h, fin=corte, abierta_por=ana,
                                   motivo_cierre=motivo(MotivoCierreTurno.ENTREGA))
    AsignacionTurno.objects.create(lote=lote, operador=benito, inicio=corte, abierta_por=benito)
    assert lote.asignaciones.count() == 2


def test_en_lotes_distintos_si_pueden_coincidir(lote, ana, benito, hace_8h):
    otro = Lote.objects.create(codigo="L-002", receta=lote.receta, fecha_inicio=hace_8h)
    AsignacionTurno.objects.create(lote=lote, operador=ana, inicio=hace_8h, abierta_por=ana)
    AsignacionTurno.objects.create(lote=otro, operador=benito, inicio=hace_8h, abierta_por=benito)


@pytest.mark.parametrize("campos", [
    {"fin_horas": -1, "motivo": MotivoCierreTurno.ENTREGA},   # termina antes de empezar
    {"fin_horas": 1, "motivo": None},                          # cerrado sin motivo
    {"fin_horas": None, "motivo": MotivoCierreTurno.ENTREGA},  # abierto con motivo
])
def test_la_base_de_datos_exige_coherencia_de_fin_y_motivo(lote, ana, hace_8h, campos):
    fin = None if campos["fin_horas"] is None else hace_8h + timedelta(hours=campos["fin_horas"])
    with pytest.raises(IntegrityError), transaction.atomic():
        AsignacionTurno.objects.create(lote=lote, operador=ana, inicio=hace_8h, fin=fin, abierta_por=ana,
                                       motivo_cierre=motivo(campos["motivo"]) if campos["motivo"] else None)


# ---------- Iniciar, relevar y entregar ----------

def test_un_operador_toma_el_lote(lote, ana):
    turno = asignaciones.iniciar_turno(lote, ana, por=ana)
    assert (turno.operador, turno.fin, turno.abierta_por) == (ana, None, ana)
    assert asignaciones.asignacion_abierta(lote) == turno
    evento = lote.eventos.get(tipo__nombre=TipoEventoLote.INICIO_TURNO)
    assert "Ana Pérez queda a cargo" in evento.detalle
    auditado = EventoAuditoria.objects.get(entidad="asignacion_turno")
    assert (auditado.accion.nombre, auditado.entidad_id) == (AccionAuditoria.CREACION, turno.pk)


def test_tomar_un_lote_ocupado_es_un_relevo(lote, ana, benito):
    turno_ana = asignaciones.iniciar_turno(lote, ana, por=ana, ahora=timezone.now() - timedelta(hours=2))
    turno_benito = asignaciones.iniciar_turno(lote, benito, por=benito)

    turno_ana.refresh_from_db()
    assert turno_ana.motivo_cierre.nombre == MotivoCierreTurno.RELEVO
    assert turno_ana.cerrada_por == benito
    assert turno_benito.inicio == turno_ana.fin            # sin hueco ni cruce
    assert "releva a Ana Pérez" in lote.eventos.get(tipo__nombre=TipoEventoLote.INICIO_TURNO,
                                                    usuario=benito).detalle


def test_no_se_toma_dos_veces_el_mismo_lote(lote, ana):
    asignaciones.iniciar_turno(lote, ana, por=ana)
    with pytest.raises(OperacionNoPermitida, match="ya está a cargo"):
        asignaciones.iniciar_turno(lote, ana, por=ana)


def test_solo_un_operador_activo_queda_a_cargo(lote, ana, supervisora):
    with pytest.raises(OperacionNoPermitida, match="no tiene rol Operador"):
        asignaciones.iniciar_turno(lote, supervisora, por=supervisora)
    ana.estado = EstadoUsuario.objects.get(nombre=EstadoUsuario.INACTIVO)
    ana.save()
    with pytest.raises(OperacionNoPermitida, match="inactiva"):
        asignaciones.iniciar_turno(lote, ana, por=supervisora)


def test_un_operador_no_inicia_el_turno_de_otro_pero_un_supervisor_si(lote, ana, benito, supervisora):
    with pytest.raises(OperacionNoPermitida, match="tu propio turno"):
        asignaciones.iniciar_turno(lote, benito, por=ana)
    turno = asignaciones.iniciar_turno(lote, benito, por=supervisora)
    assert (turno.operador, turno.abierta_por) == (benito, supervisora)
    assert "asignado por Sofía Rojas" in lote.eventos.get(tipo__nombre=TipoEventoLote.INICIO_TURNO).detalle


def test_un_lote_cerrado_no_admite_turnos(lote, ana, admin):
    gestion.cerrar_lote(lote, por=admin)
    with pytest.raises(OperacionNoPermitida, match="está cerrado"):
        asignaciones.iniciar_turno(Lote.objects.get(pk=lote.pk), ana, por=ana)


def test_el_operador_entrega_su_turno(lote, ana):
    turno = asignaciones.iniciar_turno(lote, ana, por=ana, ahora=timezone.now() - timedelta(hours=1))
    asignaciones.entregar_turno(turno, por=ana)
    turno.refresh_from_db()
    assert turno.fin is not None
    assert turno.motivo_cierre.nombre == MotivoCierreTurno.ENTREGA
    assert asignaciones.asignacion_abierta(lote) is None
    assert lote.eventos.filter(tipo__nombre=TipoEventoLote.FIN_TURNO).count() == 1
    cierres = EventoAuditoria.objects.filter(entidad="asignacion_turno", accion__nombre=AccionAuditoria.CIERRE)
    assert cierres.count() == 1


def test_otro_operador_no_entrega_un_turno_ajeno(lote, ana, benito):
    turno = asignaciones.iniciar_turno(lote, ana, por=ana)
    with pytest.raises(OperacionNoPermitida, match="tu propio turno"):
        asignaciones.entregar_turno(turno, por=benito)


def test_un_supervisor_cierra_un_turno_olvidado(lote, ana, supervisora):
    turno = asignaciones.iniciar_turno(lote, ana, por=ana, ahora=timezone.now() - timedelta(hours=13))
    asignaciones.entregar_turno(turno, por=supervisora)
    turno.refresh_from_db()
    assert (turno.motivo_cierre.nombre, turno.cerrada_por) == (MotivoCierreTurno.CIERRE_SUPERVISOR, supervisora)
    with pytest.raises(OperacionNoPermitida, match="ya estaba cerrado"):
        asignaciones.entregar_turno(turno, por=supervisora)


# ---------- Cierre y eliminación de lote ----------

def test_cerrar_el_lote_cierra_el_turno_en_curso(lote, ana, admin):
    turno = asignaciones.iniciar_turno(lote, ana, por=ana, ahora=timezone.now() - timedelta(hours=1))
    gestion.cerrar_lote(lote, por=admin)
    turno.refresh_from_db()
    lote.refresh_from_db()
    assert turno.motivo_cierre.nombre == MotivoCierreTurno.CIERRE_LOTE
    assert turno.fin == lote.fecha_cierre


def test_eliminar_un_lote_sin_batches_borra_sus_turnos(lote, ana, admin):
    asignaciones.iniciar_turno(lote, ana, por=ana)
    gestion.eliminar_lote(lote, por=admin)
    assert not Lote.objects.exists()
    assert not AsignacionTurno.objects.exists()


# ---------- Atribución en la ingesta (RF-22) ----------

def test_la_inspeccion_queda_a_nombre_del_operador_a_cargo(lote, ana, hace_8h):
    turno = asignaciones.iniciar_turno(lote, ana, por=ana, ahora=hace_8h + timedelta(hours=1))
    inspeccion = medir(lote, hace_8h + timedelta(hours=2), 1)
    assert (inspeccion.operador, inspeccion.asignacion) == (ana, turno)


def test_sin_turno_la_inspeccion_queda_sin_operador(lote, ana, hace_8h):
    asignaciones.iniciar_turno(lote, ana, por=ana, ahora=hace_8h + timedelta(hours=1))
    antes_del_turno = medir(lote, hace_8h + timedelta(minutes=30), 1)
    assert (antes_del_turno.operador, antes_del_turno.asignacion) == (None, None)
    assert antes_del_turno.estado.nombre == "Aprobado"  # el estado se calcula igual


def test_en_el_instante_del_relevo_responde_quien_entra(lote, ana, benito, hace_8h):
    asignaciones.iniciar_turno(lote, ana, por=ana, ahora=hace_8h)
    turno_benito = asignaciones.iniciar_turno(lote, benito, por=benito, ahora=hace_8h + timedelta(hours=4))
    justo_antes = medir(lote, turno_benito.inicio - timedelta(microseconds=1), 1)
    en_el_relevo = medir(lote, turno_benito.inicio, 2)
    assert justo_antes.operador == ana
    assert en_el_relevo.operador == benito


def test_una_entrega_tardia_se_atribuye_a_quien_estaba_al_capturar(lote, ana, benito, hace_8h):
    """La cola del simulador puede entregar tarde (RNF-12): manda la hora de captura, no la de llegada."""
    asignaciones.iniciar_turno(lote, ana, por=ana, ahora=hace_8h)
    asignaciones.iniciar_turno(lote, benito, por=benito, ahora=hace_8h + timedelta(hours=4))
    llega_tarde = medir(lote, hace_8h + timedelta(hours=1), 1)   # se registra ahora, con Benito a cargo
    assert llega_tarde.operador == ana


def test_cerrar_el_turno_despues_no_cambia_la_atribucion(lote, ana, supervisora, hace_8h):
    turno = asignaciones.iniciar_turno(lote, ana, por=ana, ahora=hace_8h)
    inspeccion = medir(lote, hace_8h + timedelta(hours=1), 1)
    asignaciones.entregar_turno(turno, por=supervisora)
    inspeccion.refresh_from_db()
    assert inspeccion.operador == ana


def test_la_base_de_datos_exige_operador_y_turno_juntos(lote, ana, hace_8h):
    inspeccion = medir(lote, hace_8h + timedelta(hours=1), 1)
    with pytest.raises(IntegrityError), transaction.atomic():
        Inspeccion.objects.filter(pk=inspeccion.pk).update(operador=ana)


# ---------- Turno retroactivo (RF-27) ----------

def test_el_turno_retroactivo_atribuye_solo_las_inspecciones_sin_operador(lote, ana, benito, supervisora, hace_8h):
    sin_operador = medir(lote, hace_8h + timedelta(hours=1), 1)
    turno_benito = asignaciones.iniciar_turno(lote, benito, por=benito, ahora=hace_8h + timedelta(hours=3))
    de_benito = medir(lote, hace_8h + timedelta(hours=3, minutes=30), 2)
    asignaciones.entregar_turno(turno_benito, por=benito, ahora=hace_8h + timedelta(hours=4))

    turno, atribuidas = asignaciones.registrar_turno_retroactivo(
        lote, ana, hace_8h, hace_8h + timedelta(hours=2), por=supervisora,
    )
    assert atribuidas == 1
    assert turno.regularizada and turno.motivo_cierre.nombre == MotivoCierreTurno.RETROACTIVO
    sin_operador.refresh_from_db()
    de_benito.refresh_from_db()
    assert sin_operador.operador == ana
    assert de_benito.operador == benito                    # lo ya atribuido no cambia (RN-10)

    auditado = EventoAuditoria.objects.get(entidad="asignacion_turno", entidad_id=turno.pk)
    assert auditado.valor_nuevo["inspecciones_atribuidas"] == 1
    assert auditado.valor_nuevo["regularizada"] is True
    assert EventoLote.objects.filter(lote=lote, detalle__startswith="Turno registrado después").exists()


def test_el_turno_retroactivo_no_se_cruza_con_otro(lote, ana, benito, supervisora, hace_8h):
    asignaciones.iniciar_turno(lote, benito, por=benito, ahora=hace_8h + timedelta(hours=1))  # sigue abierto
    with pytest.raises(OperacionNoPermitida, match="ya tiene un operador a cargo"):
        asignaciones.registrar_turno_retroactivo(lote, ana, hace_8h, hace_8h + timedelta(hours=2), por=supervisora)
    assert lote.asignaciones.count() == 1


@pytest.mark.parametrize("desde_h, hasta_h, mensaje", [
    (2, 1, "posterior al inicio"),
    (7, 9, "no puede ser futuro"),
    (-1, 1, "no puede empezar antes"),
])
def test_el_turno_retroactivo_valida_el_horario(lote, ana, supervisora, hace_8h, desde_h, hasta_h, mensaje):
    with pytest.raises(OperacionNoPermitida, match=mensaje):
        asignaciones.registrar_turno_retroactivo(
            lote, ana, hace_8h + timedelta(hours=desde_h), hace_8h + timedelta(hours=hasta_h), por=supervisora,
        )


def test_el_turno_retroactivo_no_termina_despues_del_cierre_del_lote(lote, ana, supervisora, admin, hace_8h):
    gestion.cerrar_lote(lote, por=admin)
    lote.refresh_from_db()
    with pytest.raises(OperacionNoPermitida, match="no puede terminar después"):
        asignaciones.registrar_turno_retroactivo(
            lote, ana, hace_8h, lote.fecha_cierre + timedelta(minutes=1), por=supervisora,
            ahora=lote.fecha_cierre + timedelta(hours=1),
        )


def test_un_operador_no_registra_turnos_retroactivos(lote, ana, hace_8h):
    with pytest.raises(OperacionNoPermitida, match="Supervisor"):
        asignaciones.registrar_turno_retroactivo(lote, ana, hace_8h, hace_8h + timedelta(hours=1), por=ana)
