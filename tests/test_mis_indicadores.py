"""HU16 y auditoría de las consultas por operador (observación 11 del docente, ES3).

HU16 (Operador): «necesito ver mis propios indicadores del turno y del mes, para saber cómo voy sin
depender de otra persona». RNF-14: los indicadores individuales son datos personales; el operador ve
solo los suyos y cada consulta comparativa queda en la auditoría.
Las fechas del mes son fijas (noviembre de 2026) para que las pruebas no dependan del día en que corren.
"""

from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from django.utils import timezone

from auditoria.models import AccionAuditoria, EventoAuditoria
from inspecciones.consultas import IndicadoresDelOperador, horas_a_cargo
from inspecciones.servicios_ingesta import registrar_inspeccion
from produccion import asignaciones
from produccion.models import Lote
from recetas.models import Receta
from usuarios.models import Rol, Usuario

pytestmark = pytest.mark.django_db

SANTIAGO = ZoneInfo("America/Santiago")
URL = "/reportes/mis-indicadores/"


def instante(texto):
    return datetime.fromisoformat(texto).replace(tzinfo=SANTIAGO)


def persona(rol, nombre):
    return Usuario.objects.create_user(f"{nombre.split()[0].lower()}@aza.cl", None, nombre_completo=nombre,
                                       rol=Rol.objects.get(nombre=rol))


@pytest.fixture
def noviembre():
    """Ana: turno del 10-11 08:00 al 16:00 en R-06 (2 aprobadas, 1 advertencia, 1 rechazada). Benito: 1 en R-08."""
    ana, benito = persona(Rol.OPERADOR, "Ana Pérez"), persona(Rol.OPERADOR, "Benito Soto")
    r06 = Receta.objects.create(codigo="R-06", espesor_mm=6, materialidad="SAE 1008", limite_min=170, limite_max=190)
    r08 = Receta.objects.create(codigo="R-08", espesor_mm=8, materialidad="SAE 1010", limite_min=160, limite_max=185)
    l1 = Lote.objects.create(codigo="L-001", receta=r06, fecha_inicio=instante("2026-11-10 07:00"))
    l2 = Lote.objects.create(codigo="L-002", receta=r08, fecha_inicio=instante("2026-11-10 07:00"))
    numero = iter(range(1, 100))

    def medir(lote, cuando, angulo):
        n = next(numero)
        return registrar_inspeccion(codigo_lote=lote.codigo, codigo_batch=f"B-{n}", id_externo=f"I-{n}",
                                    angulo_grados=Decimal(angulo), capturada_en=instante(cuando)).inspeccion

    turno = asignaciones.iniciar_turno(l1, ana, por=ana, ahora=instante("2026-11-10 08:00"))
    asignaciones.iniciar_turno(l2, benito, por=benito, ahora=instante("2026-11-10 08:00"))
    medir(l1, "2026-11-10 09:00", "180")
    medir(l1, "2026-11-10 10:00", "181")
    medir(l1, "2026-11-10 11:00", "189.5")   # aprobada, cerca del límite: advertencia
    medir(l1, "2026-11-10 12:00", "200")     # rechazada: alerta crítica
    medir(l2, "2026-11-10 09:00", "170")
    asignaciones.entregar_turno(turno, por=ana, ahora=instante("2026-11-10 16:00"))
    return {"ana": ana, "benito": benito, "l1": l1}


# ---------- Reglas ----------

def test_horas_a_cargo_recorta_al_periodo_y_suma_tramos():
    inicio, fin = instante("2026-11-01 00:00"), instante("2026-12-01 00:00")
    tramos = [
        (instante("2026-10-31 22:00"), instante("2026-11-01 06:00")),   # 6 h dentro del mes
        (instante("2026-11-10 08:00"), instante("2026-11-10 16:00")),   # 8 h
        (instante("2026-11-30 22:00"), None),                           # sigue abierto: 2 h hasta fin de mes
    ]
    assert horas_a_cargo(tramos, inicio, fin) == Decimal("16.0")


# ---------- Cálculo ----------

def test_indicadores_del_mes_de_la_operadora(noviembre):
    fila = IndicadoresDelOperador.del_periodo(noviembre["ana"], date(2026, 11, 1), date(2026, 11, 30))

    assert (fila["total"], fila["aprobadas"], fila["rechazadas"]) == (4, 3, 1)
    assert fila["tasa_texto"] == "75,0 %"
    assert fila["advertencias"] == 1
    assert fila["pct_advertencias"] == Decimal("25.0")
    assert fila["alertas"] == 2                  # la advertencia y la crítica
    assert fila["horas"] == Decimal("8.0")
    assert not fila["suficiente"]                # menos de 30: muestra insuficiente (RN-11)


def test_el_mes_solo_cuenta_lo_atribuido_a_esa_persona(noviembre):
    fila = IndicadoresDelOperador.del_periodo(noviembre["benito"], date(2026, 11, 1), date(2026, 11, 30))
    assert (fila["total"], fila["aprobadas"]) == (1, 1)


def test_otro_mes_sale_en_cero(noviembre):
    fila = IndicadoresDelOperador.del_periodo(noviembre["ana"], date(2026, 10, 1), date(2026, 10, 31))
    assert (fila["total"], fila["horas"], fila["tasa"]) == (0, Decimal("0.0"), None)


def test_indicadores_del_turno_en_curso(noviembre):
    turno = asignaciones.iniciar_turno(noviembre["l1"], noviembre["ana"], por=noviembre["ana"])
    ahora = timezone.now()
    registrar_inspeccion(codigo_lote="L-001", codigo_batch="B-T", id_externo="I-T",
                         angulo_grados=Decimal("200"), capturada_en=ahora)

    fila = IndicadoresDelOperador.del_turno(turno, ahora=ahora + timedelta(minutes=30))

    assert (fila["total"], fila["rechazadas"], fila["alertas"]) == (1, 1, 1)
    assert fila["lote"] == "L-001"
    assert fila["horas"] == Decimal("0.5")


# ---------- Pantalla «Mis indicadores» ----------

def test_la_operadora_ve_sus_indicadores_del_mes_elegido(client, noviembre):
    client.force_login(noviembre["ana"])
    respuesta = client.get(URL, {"mes": "2026-11"})
    html = respuesta.content.decode()

    assert respuesta.status_code == 200
    assert respuesta.context["del_mes"]["total"] == 4
    assert "Mes de noviembre 2026" in html
    assert "No tienes un turno en curso" in html
    assert "Muestra insuficiente" in html
    assert 'value="2026-11"' in html                       # el selector muestra el mes elegido
    assert "Aceros AZA</a> / <strong>Mis indicadores" in html or ">Mis indicadores<" in html


def test_sin_mes_muestra_el_mes_actual(client, noviembre):
    client.force_login(noviembre["ana"])
    hoy = timezone.localdate()
    assert client.get(URL).context["mes"] == date(hoy.year, hoy.month, 1)


@pytest.mark.parametrize("mes", ["2026-13", "texto", "2999-01"])
def test_un_mes_invalido_o_futuro_se_rechaza(client, noviembre, mes):
    client.force_login(noviembre["ana"])
    respuesta = client.get(URL, {"mes": mes})
    assert respuesta.status_code == 200
    assert "del_mes" not in respuesta.context


def test_con_turno_en_curso_muestra_sus_cifras(client, noviembre):
    asignaciones.iniciar_turno(noviembre["l1"], noviembre["ana"], por=noviembre["ana"])
    client.force_login(noviembre["ana"])
    html = client.get(URL).content.decode()
    assert "Lote <strong>L-001</strong>" in html


def test_la_pantalla_no_acepta_ver_a_otra_persona(client, noviembre):
    """No hay parámetro de usuario: aunque se agregue uno a la URL, se muestran los propios."""
    client.force_login(noviembre["benito"])
    respuesta = client.get(URL, {"mes": "2026-11", "operador": noviembre["ana"].pk})
    assert respuesta.context["del_mes"]["total"] == 1


@pytest.mark.parametrize("rol", [Rol.SUPERVISOR, Rol.ADMINISTRADOR])
def test_supervisor_y_administrador_no_tienen_mis_indicadores(client, rol):
    client.force_login(persona(rol, "Jefa Prueba"))
    assert client.get(URL).status_code == 403


def test_el_menu_del_operador_lleva_a_mis_indicadores(client, noviembre):
    client.force_login(noviembre["ana"])
    assert f'href="{URL}"' in client.get("/monitoreo/").content.decode()


# ---------- Auditoría de las consultas por operador (RNF-14) ----------

@pytest.fixture
def supervisora(client):
    usuaria = persona(Rol.SUPERVISOR, "Sofía Rojas")
    client.force_login(usuaria)
    return usuaria


def test_comparar_operadores_queda_en_la_auditoria(client, noviembre, supervisora):
    client.get("/reportes/comparar-operadores/", {"operadores": [noviembre["ana"].pk, noviembre["benito"].pk],
                                                 "desde": "2026-11-01", "hasta": "2026-11-30"})

    evento = EventoAuditoria.objects.get(accion__nombre=AccionAuditoria.CONSULTA)
    assert (evento.usuario, evento.entidad) == (supervisora, "operador")
    assert evento.valor_nuevo == {"consulta": "Comparación de operadores", "desde": "01-11-2026",
                                  "hasta": "30-11-2026", "operadores": "Ana Pérez, Benito Soto"}


def test_una_comparacion_invalida_no_se_audita(client, noviembre, supervisora):
    client.get("/reportes/comparar-operadores/", {"operadores": [noviembre["ana"].pk]})
    assert not EventoAuditoria.objects.filter(accion__nombre=AccionAuditoria.CONSULTA).exists()


def test_los_indicadores_por_operador_quedan_en_la_auditoria(client, noviembre, supervisora):
    client.get("/reportes/indicadores/")

    evento = EventoAuditoria.objects.get(accion__nombre=AccionAuditoria.CONSULTA)
    assert evento.valor_nuevo == {"consulta": "Indicadores por operador", "desde": "inicio del historial",
                                  "hasta": "hoy"}


def test_la_operadora_viendo_lo_suyo_no_llena_la_auditoria(client, noviembre):
    client.force_login(noviembre["ana"])
    client.get(URL)
    assert not EventoAuditoria.objects.filter(accion__nombre=AccionAuditoria.CONSULTA).exists()
