"""Pruebas del comando generar_datos_demo (módulo 7 · contrato K-9).

Comprueban que los datos de demostración cumplen las mismas reglas que los datos reales:
que pasan por la ingesta, que los lotes tienen sus eventos y su auditoría, y que la línea
de tiempo es coherente (nada se mide antes de abrir el lote ni después de cerrarlo).
"""

from datetime import datetime, timedelta
from decimal import Decimal
from io import StringIO
from zoneinfo import ZoneInfo

import pytest
from django.core.management import CommandError, call_command

from alertas.models import Alerta
from alertas.reglas import severidad_alerta
from auditoria.models import EventoAuditoria
from inspecciones import datos_demo
from inspecciones.models import EstadoInspeccion, Inspeccion
from inspecciones.servicios_ingesta import calcular_estado
from produccion.models import EstadoLote, EventoLote, Lote, TipoEventoLote, Turno
from recetas.models import EstadoReceta, Receta
from usuarios.models import EstadoUsuario, Rol, Usuario

pytestmark = pytest.mark.django_db

AHORA = datetime(2026, 11, 14, 18, 0, tzinfo=ZoneInfo("America/Santiago"))
P = datos_demo.PREFIJO


@pytest.fixture
def admin():
    return Usuario.objects.create_user("admin@aza.cl", "Zx9qLm2vTb", nombre_completo="Admin",
                                       rol=Rol.objects.get(nombre=Rol.ADMINISTRADOR))


@pytest.fixture
def resumen(admin):
    return datos_demo.generar(admin, horas=8, intervalo_minutos=5, ahora=AHORA)


def lote(codigo):
    return Lote.objects.get(codigo=f"{P}{codigo}")


# ---------- Lo que crea ----------

def test_crea_tres_recetas_tres_lotes_y_sus_inspecciones(resumen):
    assert (resumen.recetas, resumen.lotes) == (3, 3)
    # 8 h cada 5 min: L-001 y L-002 tienen 4 h (48 c/u) y L-003 8 h (96)
    assert resumen.inspecciones == Inspeccion.objects.count() == 48 + 48 + 96
    assert Lote.objects.get(codigo=f"{P}L-001").batches.count() == 48


def test_todo_lleva_el_prefijo_demosim(resumen):
    assert all(c.startswith(P) for c in Receta.objects.values_list("codigo", flat=True))
    assert all(c.startswith(P) for c in Lote.objects.values_list("codigo", flat=True))


def test_aparecen_los_tres_estados_y_las_dos_severidades(resumen):
    estados = set(Inspeccion.objects.values_list("estado__nombre", flat=True))
    severidades = set(Alerta.objects.values_list("severidad__nombre", flat=True))

    assert estados == {EstadoInspeccion.APROBADO, EstadoInspeccion.RECHAZADO, EstadoInspeccion.SIN_RECETA}
    assert severidades == {"Crítica", "Advertencia"}
    assert resumen.alertas == Alerta.objects.count()


# ---------- Pasan por las reglas reales ----------

def test_cada_inspeccion_cumple_la_regla_de_estado_y_la_copia_de_limites(resumen):
    for insp in Inspeccion.objects.all():
        assert insp.estado.nombre == calcular_estado(insp.angulo_grados, insp.limite_min_aplicado,
                                                     insp.limite_max_aplicado)
        if insp.receta is not None:
            assert (insp.limite_min_aplicado, insp.limite_max_aplicado) == (insp.receta.limite_min,
                                                                            insp.receta.limite_max)


def test_cada_alerta_corresponde_a_su_inspeccion(resumen):
    for insp in Inspeccion.objects.all():
        esperada = severidad_alerta(insp.estado.nombre, insp.angulo_grados, insp.limite_min_aplicado,
                                    insp.limite_max_aplicado, insp.umbral_aplicado)
        alerta = Alerta.objects.filter(inspeccion=insp).first()
        assert (alerta.severidad.nombre if alerta else None) == esperada


def test_sin_receta_solo_despues_de_deshabilitar_r10(resumen):
    """RN-04 real: «Sin receta» aparece solo cuando la receta del lote está deshabilitada."""
    r10 = Receta.objects.get(codigo=f"{P}R-10")
    corte = AHORA - timedelta(hours=2)  # último cuarto de 8 h
    sin_receta = Inspeccion.objects.filter(estado__nombre=EstadoInspeccion.SIN_RECETA)

    assert r10.estado.nombre == EstadoReceta.DESHABILITADA
    assert set(sin_receta.values_list("batch__lote__codigo", flat=True)) == {f"{P}L-003"}
    assert all(i.capturada_en > corte for i in sin_receta)
    assert not lote("L-003").batches.filter(timestamp_gatillo__lt=corte, inspecciones__receta__isnull=True).exists()


def test_las_inspecciones_no_tienen_token(resumen):
    """D-08: los datos cargados por comando dejan el token vacío."""
    assert not Inspeccion.objects.filter(token_ingesta__isnull=False).exists()


# ---------- Lotes: eventos, auditoría y línea de tiempo ----------

def test_los_lotes_tienen_estado_y_fechas_coherentes(resumen):
    l1, l2, l3 = lote("L-001"), lote("L-002"), lote("L-003")

    assert l1.estado.nombre == EstadoLote.CERRADO
    assert l1.fecha_inicio == AHORA - timedelta(hours=8)
    assert l1.fecha_cierre == AHORA - timedelta(hours=4)
    assert (l2.estado.nombre, l3.estado.nombre) == (EstadoLote.ABIERTO, EstadoLote.ABIERTO)
    assert l2.fecha_inicio == AHORA - timedelta(hours=4)


def test_el_turno_corresponde_a_la_hora_de_apertura(resumen):
    assert lote("L-001").turno == Turno.de_la_hora(AHORA - timedelta(hours=8))  # 10:00 → Mañana
    assert lote("L-002").turno == Turno.de_la_hora(AHORA - timedelta(hours=4))  # 14:00 → Tarde


def test_cada_lote_tiene_sus_eventos_de_apertura_y_cierre(resumen):
    l1 = lote("L-001")
    eventos = list(l1.eventos.values_list("tipo__nombre", "ocurrido_en"))

    assert eventos == [
        (TipoEventoLote.APERTURA, l1.fecha_inicio), (TipoEventoLote.INICIO_TURNO, l1.fecha_inicio),  # Ana
        (TipoEventoLote.FIN_TURNO, l1.fecha_cierre), (TipoEventoLote.CIERRE, l1.fecha_cierre),
    ]
    assert EventoLote.objects.filter(tipo__nombre=TipoEventoLote.APERTURA).count() == 3


def test_los_turnos_de_operador_y_la_atribucion(resumen):
    """SC-01: Ana en L-001 y L-002; Benito toma L-003 media hora después de abrir; Carla lo releva a la mitad."""
    assert (resumen.operadores, resumen.turnos) == (3, 4)
    l1, l3 = lote("L-001"), lote("L-003")
    turno_ana = l1.asignaciones.get()
    assert (turno_ana.operador.email, turno_ana.inicio, turno_ana.fin) == (
        "demosim-ana@aceros-aza.local", l1.fecha_inicio, l1.fecha_cierre)
    benito, carla = l3.asignaciones.order_by("inicio")
    assert benito.fin == carla.inicio == AHORA - timedelta(hours=4)
    assert benito.motivo_cierre.nombre == "Relevo" and carla.fin is None

    sin_operador = Inspeccion.objects.filter(operador__isnull=True)
    assert set(sin_operador.values_list("batch__lote__codigo", flat=True)) == {f"{P}L-003"}
    assert sin_operador.count() == 6                     # media hora a 5 min: 6 mediciones
    for insp in Inspeccion.objects.exclude(operador__isnull=True).select_related("asignacion"):
        assert insp.asignacion.inicio <= insp.capturada_en
        assert insp.asignacion.fin is None or insp.capturada_en < insp.asignacion.fin
    assert not Usuario.objects.filter(email__startswith="demosim-").exclude(password__startswith="!").exists()


def test_ninguna_inspeccion_queda_fuera_del_periodo_de_su_lote(resumen):
    for insp in Inspeccion.objects.select_related("batch__lote"):
        lote_ = insp.batch.lote
        assert insp.capturada_en > lote_.fecha_inicio
        assert lote_.fecha_cierre is None or insp.capturada_en < lote_.fecha_cierre
        assert insp.registrada_en == insp.capturada_en + datos_demo.REGISTRO_DEMORA


def test_la_auditoria_registra_al_administrador(resumen, admin):
    """Recetas, lotes, cierre y deshabilitación quedan en la bitácora a nombre de quien ejecutó el comando."""
    eventos = EventoAuditoria.objects.filter(usuario=admin)

    assert eventos.filter(entidad="receta").count() == 4   # 3 creaciones + 1 deshabilitación
    assert eventos.filter(entidad="lote").count() == 4     # 3 creaciones + 1 cierre


# ---------- Repetir y borrar ----------

def test_no_se_carga_dos_veces(resumen, admin):
    with pytest.raises(datos_demo.DatosDemoExistentes):
        datos_demo.generar(admin, ahora=AHORA)


def test_la_misma_semilla_da_los_mismos_angulos(admin):
    datos_demo.generar(admin, ahora=AHORA)
    primeros = list(Inspeccion.objects.order_by("capturada_en", "id").values_list("angulo_grados", flat=True))
    datos_demo.borrar()
    datos_demo.generar(admin, ahora=AHORA)

    assert list(Inspeccion.objects.order_by("capturada_en", "id").values_list("angulo_grados", flat=True)) == primeros


def test_borrar_elimina_solo_lo_demosim(resumen):
    otra = Receta.objects.create(codigo="R-REAL", espesor_mm=Decimal(6), materialidad="SAE 1008",
                                 limite_min=Decimal(170), limite_max=Decimal(190))
    auditoria_antes = EventoAuditoria.objects.count()

    datos_demo.borrar()

    assert not datos_demo.existen()
    assert not Inspeccion.objects.exists() and not Alerta.objects.exists()
    assert Receta.objects.filter(pk=otra.pk).exists()
    assert EventoAuditoria.objects.count() == auditoria_antes  # la bitácora no se toca


# ---------- El comando ----------

def test_el_comando_carga_e_informa(admin):
    salida = StringIO()

    call_command("generar_datos_demo", "--horas", "2", "--intervalo", "10", stdout=salida)

    assert "3 recetas, 3 lotes, 24 inspecciones" in salida.getvalue()
    assert "admin@aza.cl" in salida.getvalue()


def test_el_comando_sin_borrar_no_duplica(admin):
    call_command("generar_datos_demo", "--horas", "1", stdout=StringIO())

    with pytest.raises(CommandError, match="--borrar"):
        call_command("generar_datos_demo", "--horas", "1", stdout=StringIO())


def test_el_comando_con_borrar_recarga(admin):
    call_command("generar_datos_demo", "--horas", "1", stdout=StringIO())
    call_command("generar_datos_demo", "--horas", "1", "--borrar", stdout=StringIO())

    assert Lote.objects.filter(codigo__startswith=P).count() == 3


def test_solo_borrar(admin):
    call_command("generar_datos_demo", "--horas", "1", stdout=StringIO())
    call_command("generar_datos_demo", "--solo-borrar", stdout=StringIO())

    assert not datos_demo.existen()


def test_el_comando_exige_un_administrador_activo():
    with pytest.raises(CommandError, match="Administrador"):
        call_command("generar_datos_demo", stdout=StringIO())


def test_el_comando_rechaza_un_correo_que_no_es_administrador(admin):
    Usuario.objects.create_user("op@aza.cl", "Zx9qLm2vTb", nombre_completo="Op")  # rol Operador

    with pytest.raises(CommandError, match=r"op@aza.cl"):
        call_command("generar_datos_demo", "--usuario", "op@aza.cl", stdout=StringIO())


def test_un_administrador_inactivo_no_sirve(admin):
    admin.estado = EstadoUsuario.objects.get(nombre=EstadoUsuario.INACTIVO)
    admin.save()

    with pytest.raises(CommandError):
        call_command("generar_datos_demo", stdout=StringIO())



def test_los_batches_de_demostracion_no_usan_el_prefijo_del_simulador(resumen):
    """Si usaran «B-» como el simulador, al simular sobre un lote DEMOSIM- la API respondería 409."""
    from produccion.models import Batch

    codigos = Batch.objects.filter(lote__codigo__startswith=P).values_list("codigo_externo", flat=True)
    assert all(c.startswith(datos_demo.PREFIJO_BATCH) for c in codigos)
    assert not any(c.startswith("B-") for c in codigos)
