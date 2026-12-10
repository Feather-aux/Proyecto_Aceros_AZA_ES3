"""Dónde se ve el operador a cargo de una inspección (SC-01 · RF-23).

Detalle, monitoreo en curso (HTML y JSON), historial con filtro, exportación CSV y trazabilidad.
"""

import csv
import io
from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from inspecciones.exportacion import ENCABEZADOS
from inspecciones.servicios_ingesta import registrar_inspeccion
from produccion import asignaciones
from produccion.models import Lote
from recetas.models import Receta
from usuarios.models import Rol, Usuario

pytestmark = pytest.mark.django_db


def persona(rol, nombre):
    return Usuario.objects.create_user(f"{nombre.split()[0].lower()}@aza.cl", None, nombre_completo=nombre,
                                       rol=Rol.objects.get(nombre=rol))


@pytest.fixture
def escenario():
    """Lote con una inspección sin operador, una de Ana y una de Benito."""
    ana, benito = persona(Rol.OPERADOR, "Ana Pérez"), persona(Rol.OPERADOR, "Benito Soto")
    receta = Receta.objects.create(codigo="R-06", espesor_mm=6, materialidad="SAE 1008", limite_min=170,
                                   limite_max=190)
    inicio = timezone.now() - timedelta(hours=6)
    lote = Lote.objects.create(codigo="L-001", receta=receta, fecha_inicio=inicio)

    def medir(horas, numero):
        return registrar_inspeccion(codigo_lote="L-001", codigo_batch=f"B-{numero}", id_externo=f"I-{numero}",
                                    angulo_grados=Decimal("180"), capturada_en=inicio + timedelta(hours=horas)
                                    ).inspeccion

    sin = medir(0.5, 1)
    asignaciones.iniciar_turno(lote, ana, por=ana, ahora=inicio + timedelta(hours=1))
    de_ana = medir(2, 2)
    asignaciones.iniciar_turno(lote, benito, por=benito, ahora=inicio + timedelta(hours=3))
    de_benito = medir(4, 3)
    return {"ana": ana, "benito": benito, "lote": lote, "sin": sin, "de_ana": de_ana, "de_benito": de_benito}


@pytest.fixture
def supervision(client):
    client.force_login(persona(Rol.SUPERVISOR, "Sofía Rojas"))
    return client


def test_el_detalle_muestra_el_operador_y_su_horario(supervision, escenario):
    html = supervision.get(f"/monitoreo/historial/{escenario['de_ana'].pk}/").content.decode()
    assert "Operador a cargo" in html and "Ana Pérez" in html and "a cargo del lote desde" in html
    html = supervision.get(f"/monitoreo/historial/{escenario['sin'].pk}/").content.decode()
    assert "Sin operador asignado" in html


def test_el_monitoreo_en_curso_informa_el_operador(supervision, escenario):
    assert supervision.get("/monitoreo/ultimo/").json()["operador"] == "Benito Soto"
    assert "Benito Soto" in supervision.get("/monitoreo/").content.decode()


def test_el_historial_muestra_y_filtra_por_operador(supervision, escenario):
    respuesta = supervision.get("/monitoreo/historial/")
    assert [f["operador"] for f in respuesta.context["filas"]] == ["Benito Soto", "Ana Pérez", "Sin operador asignado"]
    filtrado = supervision.get("/monitoreo/historial/", {"operador": escenario["ana"].pk})
    assert [f["id"] for f in filtrado.context["filas"]] == [escenario["de_ana"].pk]


def test_el_operador_no_ve_el_filtro_por_operador(client, escenario):
    client.force_login(escenario["ana"])
    html = client.get("/monitoreo/historial/").content.decode()
    assert 'name="operador"' not in html


def test_el_csv_incluye_el_operador_y_respeta_el_filtro(supervision, escenario):
    respuesta = supervision.get("/reportes/exportar/csv/", {"operador": escenario["benito"].pk})
    filas = list(csv.reader(io.StringIO(respuesta.content.decode("utf-8-sig")), delimiter=";"))
    columna = ENCABEZADOS.index("Operador a cargo")   # Robotic Systems agregó el código AZA al final
    assert filas[0] == ENCABEZADOS
    assert [fila[columna] for fila in filas[1:]] == ["Benito Soto"]


def test_la_trazabilidad_nombra_al_operador_de_cada_inspeccion(supervision, escenario):
    html = supervision.get(f"/reportes/trazabilidad/{escenario['lote'].pk}/").content.decode()
    assert "a cargo de Ana Pérez" in html
    assert "sin operador asignado" in html
    assert "Inicio de turno" in html and "releva a Ana Pérez" in html
