"""Indicadores y comparación por operador (SC-01 · RF-24, RF-25, RF-26 · RN-11).

Grupos:
- Reglas puras: rango probable (Wilson), tasa esperada según recetas, muestra mínima, formatos.
- IndicadorService.por_operador: conteos, «Sin operador asignado», orden pedido y respuesta a alertas.
- Pantallas: permisos, validación, gráfico, exportación CSV y su registro en la auditoría.
"""

import csv
import io
from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from alertas.models import Alerta
from auditoria.models import AccionAuditoria, EventoAuditoria
from inspecciones.consultas import (
    MUESTRA_MINIMA,
    IndicadorService,
    formato_diferencia,
    intervalo_wilson,
    mediana_minutos,
    muestra_suficiente,
    tasa_esperada,
)
from inspecciones.exportacion import ENCABEZADOS_OPERADORES
from inspecciones.servicios_ingesta import registrar_inspeccion
from produccion import asignaciones
from produccion.models import Lote
from recetas.models import Receta
from usuarios.models import Rol, Usuario

# ---------- Reglas puras (sin base de datos) ----------


def test_tasa_esperada_con_el_ejemplo_de_sc01():
    """Ana: solo receta difícil (planta 90 %) y logra 92 %; Benito: solo fácil (planta 97 %) y logra 96 %."""
    planta = {1: 0.90, 2: 0.97}
    esperada_ana = tasa_esperada({1: 200}, planta)
    esperada_benito = tasa_esperada({2: 200}, planta)
    assert (esperada_ana, esperada_benito) == (Decimal("90.0"), Decimal("97.0"))
    assert Decimal("92.0") - esperada_ana == Decimal("2.0")      # Ana supera lo esperado
    assert Decimal("96.0") - esperada_benito == Decimal("-1.0")  # Benito queda bajo lo esperado


def test_tasa_esperada_pondera_por_la_mezcla_de_recetas():
    assert tasa_esperada({1: 30, 2: 10}, {1: 0.90, 2: 0.70}) == Decimal("85.0")  # (30·90 + 10·70) / 40
    assert tasa_esperada({}, {1: 0.9}) is None
    assert tasa_esperada({1: 0}, {}) is None


def test_intervalo_wilson():
    minimo, maximo = intervalo_wilson(46, 4)
    assert (minimo, maximo) == (Decimal("81.2"), Decimal("96.8"))
    assert intervalo_wilson(0, 0) is None
    assert intervalo_wilson(10, 0)[1] == Decimal("100.0")  # nunca pasa de 100 %
    assert intervalo_wilson(0, 10)[0] == Decimal("0.0")


def test_con_mas_datos_el_rango_es_mas_angosto():
    poco = intervalo_wilson(9, 1)
    mucho = intervalo_wilson(900, 100)
    assert (poco[1] - poco[0]) > (mucho[1] - mucho[0])


def test_borde_de_la_muestra_minima():
    assert MUESTRA_MINIMA == 30
    assert not muestra_suficiente(20, 9)   # 29 evaluadas
    assert muestra_suficiente(20, 10)      # 30 evaluadas


@pytest.mark.parametrize("valor, texto", [
    (Decimal("2.0"), "+2,0 pts"), (Decimal("-1.5"), "−1,5 pts"), (Decimal("0.0"), "±0,0 pts"), (None, "—"),
])
def test_formato_diferencia(valor, texto):
    assert formato_diferencia(valor) == texto


def test_mediana_minutos():
    assert mediana_minutos([timedelta(minutes=1), timedelta(minutes=3), timedelta(minutes=10)]) == Decimal("3.0")
    assert mediana_minutos([]) is None


# ---------- Datos ----------

def persona(rol, nombre):
    return Usuario.objects.create_user(f"{nombre.split()[0].lower()}@aza.cl", None, nombre_completo=nombre,
                                       rol=Rol.objects.get(nombre=rol))


@pytest.fixture
def escenario(db):
    """Ana: 3 inspecciones (2 aprobadas, 1 rechazada) en R-06. Benito: 2 aprobadas en R-08. 1 sin operador."""
    ana, benito = persona(Rol.OPERADOR, "Ana Pérez"), persona(Rol.OPERADOR, "Benito Soto")
    r06 = Receta.objects.create(codigo="R-06", espesor_mm=6, materialidad="SAE 1008", limite_min=170, limite_max=190)
    r08 = Receta.objects.create(codigo="R-08", espesor_mm=8, materialidad="SAE 1010", limite_min=160, limite_max=185)
    inicio = timezone.now() - timedelta(hours=8)
    l1 = Lote.objects.create(codigo="L-001", receta=r06, fecha_inicio=inicio)
    l2 = Lote.objects.create(codigo="L-002", receta=r08, fecha_inicio=inicio)
    numero = iter(range(1, 100))

    def medir(lote, horas, angulo):
        n = next(numero)
        return registrar_inspeccion(codigo_lote=lote.codigo, codigo_batch=f"B-{n}", id_externo=f"I-{n}",
                                    angulo_grados=Decimal(angulo), capturada_en=inicio + timedelta(hours=horas)
                                    ).inspeccion

    medir(l1, 0.5, "180")                                   # sin operador
    asignaciones.iniciar_turno(l1, ana, por=ana, ahora=inicio + timedelta(hours=1))
    asignaciones.iniciar_turno(l2, benito, por=benito, ahora=inicio + timedelta(hours=1))
    medir(l1, 2, "180")
    medir(l1, 3, "181")
    rechazada = medir(l1, 4, "200")                          # rechazada: genera alerta crítica
    medir(l2, 2, "170")
    medir(l2, 3, "171")
    return {"ana": ana, "benito": benito, "rechazada": rechazada}


# ---------- IndicadorService.por_operador ----------

def test_por_operador_cuenta_y_deja_sin_operador_al_final(escenario):
    filas = IndicadorService.por_operador()
    assert [f["nombre"] for f in filas] == ["Ana Pérez", "Benito Soto", "Sin operador asignado"]
    ana, benito, sin = filas
    assert (ana["total"], ana["aprobadas"], ana["rechazadas"], ana["tasa"]) == (3, 2, 1, Decimal("66.7"))
    assert (benito["total"], benito["tasa"]) == (2, Decimal("100.0"))
    assert (sin["operador_id"], sin["total"]) == (None, 1)


def test_por_operador_compara_contra_la_planta_en_sus_recetas(escenario):
    ana, benito, _ = IndicadorService.por_operador()
    # En R-06 la planta (Ana + la inspección sin operador) logra 3 de 4 = 75 %; Ana 2 de 3.
    assert ana["esperada"] == Decimal("75.0")
    assert ana["diferencia"] == Decimal("-8.3")
    assert benito["esperada"] == Decimal("100.0")
    assert not ana["suficiente"] and not benito["suficiente"]  # muy pocos datos (RN-11)


def test_por_operador_mide_la_respuesta_a_alertas(escenario):
    alerta = Alerta.objects.get(inspeccion=escenario["rechazada"])
    Alerta.objects.filter(pk=alerta.pk).update(
        visualizada_en=alerta.emitida_en + timedelta(minutes=4), visualizada_por=escenario["ana"],
    )
    ana = IndicadorService.por_operador()[0]
    assert (ana["alertas"], ana["respuesta_min"]) == (1, Decimal("4.0"))


def test_por_operador_con_lista_conserva_el_orden_y_da_ceros(escenario):
    carla = persona(Rol.OPERADOR, "Carla Díaz")
    filas = IndicadorService.por_operador(operadores=[escenario["benito"], carla, escenario["ana"]])
    assert [f["nombre"] for f in filas] == ["Benito Soto", "Carla Díaz", "Ana Pérez"]
    assert (filas[1]["total"], filas[1]["tasa"], filas[1]["rango"]) == (0, None, None)


def test_por_operador_respeta_el_periodo(escenario):
    manana = timezone.localdate() + timedelta(days=1)
    assert IndicadorService.por_operador(desde=manana) == []


def test_por_operador_no_crece_en_consultas(escenario, django_assert_max_num_queries):
    with django_assert_max_num_queries(6):
        IndicadorService.por_operador()


# ---------- Pantallas ----------

@pytest.fixture
def supervision(client, db):
    client.force_login(persona(Rol.SUPERVISOR, "Sofía Rojas"))
    return client


@pytest.mark.parametrize("url", [
    "/reportes/comparar-operadores/", "/reportes/operadores/exportar/csv/",
])
def test_el_operador_no_ve_los_indicadores_por_operador(client, escenario, url):
    client.force_login(escenario["ana"])
    assert client.get(url).status_code == 403


def test_el_dashboard_muestra_la_seccion_por_operador(supervision, escenario):
    html = supervision.get("/reportes/indicadores/").content.decode()
    assert "Por operador" in html and "Esperada según sus recetas" in html
    assert "Muestra insuficiente" in html
    assert "/reportes/operadores/exportar/csv/" in html


def test_comparar_exige_entre_2_y_8_operadores(supervision, escenario):
    respuesta = supervision.get("/reportes/comparar-operadores/", {"operadores": [escenario["ana"].pk]})
    assert "Elige entre 2 y 8 operadores" in respuesta.content.decode()
    assert "filas" not in respuesta.context


def test_comparar_dos_operadores(supervision, escenario):
    respuesta = supervision.get("/reportes/comparar-operadores/",
                                {"operadores": [escenario["ana"].pk, escenario["benito"].pk]})
    grafico = respuesta.context["grafico"]
    assert grafico["etiquetas"] == ["Ana Pérez", "Benito Soto"]   # el orden del listado (por nombre)
    assert grafico["tasas"] == [66.7, 100.0]
    assert grafico["esperadas"] == [75.0, 100.0]
    assert grafico["suficientes"] == [False, False]
    assert "comparar_operadores.js" in respuesta.content.decode()


def test_el_csv_por_operador_y_su_auditoria(supervision, escenario):
    hoy = timezone.localdate()
    respuesta = supervision.get("/reportes/operadores/exportar/csv/", {"desde": hoy - timedelta(days=1), "hasta": hoy})
    assert respuesta["Content-Disposition"].startswith('attachment; filename="indicadores_por_operador_')
    filas = list(csv.reader(io.StringIO(respuesta.content.decode("utf-8-sig")), delimiter=";"))
    assert filas[0][0].startswith("Período: ")
    assert filas[1] == ENCABEZADOS_OPERADORES
    ana = dict(zip(ENCABEZADOS_OPERADORES, filas[2], strict=True))
    assert (ana["Operador"], ana["Inspecciones"], ana["Tasa de aprobación (%)"]) == ("Ana Pérez", "3", "66,7")
    assert ana["Muestra suficiente"] == "No"
    assert filas[-1][0] == "Sin operador asignado"

    evento = EventoAuditoria.objects.get(accion__nombre=AccionAuditoria.EXPORTACION)
    assert evento.entidad == "operador"
    assert evento.valor_nuevo["filas"] == 3
    assert evento.usuario.email == "sofía@aza.cl"


def test_exportar_el_historial_tambien_queda_en_la_auditoria(supervision, escenario):
    supervision.get("/reportes/exportar/csv/")
    evento = EventoAuditoria.objects.get(accion__nombre=AccionAuditoria.EXPORTACION)
    assert (evento.entidad, evento.valor_nuevo["formato"], evento.valor_nuevo["filas"]) == ("inspeccion", "CSV", 6)


def test_un_periodo_invalido_no_exporta(supervision, escenario):
    respuesta = supervision.get("/reportes/operadores/exportar/csv/", {"desde": "2026-11-10", "hasta": "2026-11-01"})
    assert respuesta.status_code == 302
    assert not EventoAuditoria.objects.filter(accion__nombre=AccionAuditoria.EXPORTACION).exists()
