"""Correcciones de SC-01 en el operador a cargo (hallazgos 1 y 5 de la revisión).

- La lista de lotes muestra quién está a cargo AHORA (el turno abierto), no el operador del inicio.
- La trazabilidad muestra todos los operadores que estuvieron a cargo, con su horario.
- Desactivar una cuenta cierra sus turnos abiertos: una cuenta inactiva no queda a cargo de un lote.
"""

from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from produccion import asignaciones, gestion
from produccion.models import AsignacionTurno, Lote, MotivoCierreTurno
from recetas.models import Receta
from usuarios import gestion as gestion_usuarios
from usuarios.models import Rol, Usuario

pytestmark = pytest.mark.django_db


def persona(rol, nombre):
    return Usuario.objects.create_user(f"{nombre.split()[0].lower()}@aza.cl", None, nombre_completo=nombre,
                                       rol=Rol.objects.get(nombre=rol))


@pytest.fixture
def receta():
    return Receta.objects.create(codigo="R-06", espesor_mm=6, materialidad="SAE 1008", limite_min=170,
                                 limite_max=190)


@pytest.fixture
def admin(client):
    administrador = persona(Rol.ADMINISTRADOR, "Admin Prueba")
    client.force_login(administrador)
    return administrador


def fila_de(html, codigo):
    """El HTML de la fila del lote en la tabla del listado."""
    inicio = html.index(f">{codigo}</a>")
    return html[inicio:html.index("</tr>", inicio)]


# ---------- Hallazgo 1: quién está a cargo ahora ----------

def test_la_lista_de_lotes_muestra_al_operador_actual_despues_de_un_relevo(client, admin, receta):
    ana, benito = persona(Rol.OPERADOR, "Ana Pérez"), persona(Rol.OPERADOR, "Benito Soto")
    lote = gestion.crear_lote("L-001", receta, ana, por=admin)   # Ana queda a cargo al abrir
    asignaciones.iniciar_turno(lote, benito, por=benito)          # Benito la releva

    fila = fila_de(client.get("/lotes/").content.decode(), "L-001")
    assert "Benito Soto" in fila
    assert "Ana Pérez" not in fila


def test_un_lote_abierto_sin_turno_y_un_lote_cerrado(client, admin, receta):
    Lote.objects.create(codigo="L-001", receta=receta)
    cerrado = gestion.crear_lote("L-002", receta, persona(Rol.OPERADOR, "Ana Pérez"), por=admin)
    gestion.cerrar_lote(cerrado, por=admin)

    html = client.get("/lotes/").content.decode()
    assert "Sin operador a cargo" in fila_de(html, "L-001")
    assert "Ana Pérez" not in fila_de(html, "L-002")  # cerrado: ya nadie está a cargo


def test_la_lista_no_hace_una_consulta_por_lote(client, admin, receta):
    def consultas():
        with CaptureQueriesContext(connection) as capturadas:
            client.get("/lotes/")
        return len(capturadas)

    gestion.crear_lote("L-000", receta, persona(Rol.OPERADOR, "Op0 Prueba"), por=admin)
    con_uno = consultas()
    for numero in range(1, 10):
        gestion.crear_lote(f"L-{numero:03}", receta, persona(Rol.OPERADOR, f"Op{numero} Prueba"), por=admin)
    assert consultas() == con_uno


def test_la_trazabilidad_muestra_todos_los_operadores_a_cargo(client, admin, receta):
    ana, benito = persona(Rol.OPERADOR, "Ana Pérez"), persona(Rol.OPERADOR, "Benito Soto")
    lote = gestion.crear_lote("L-001", receta, ana, por=admin)
    asignaciones.iniciar_turno(lote, benito, por=benito)

    html = client.get(f"/reportes/trazabilidad/{lote.pk}/").content.decode()
    assert "Operadores a cargo" in html
    assert "Ana Pérez" in html and "Benito Soto" in html and "en curso" in html


# ---------- Hallazgo 5: desactivar una cuenta cierra sus turnos ----------

def test_desactivar_a_un_operador_cierra_sus_turnos_abiertos(admin, receta):
    ana = persona(Rol.OPERADOR, "Ana Pérez")
    l1 = gestion.crear_lote("L-001", receta, ana, por=admin)
    l2 = gestion.crear_lote("L-002", receta, ana, por=admin)

    gestion_usuarios.cambiar_estado(ana, False, por=admin)

    assert not AsignacionTurno.objects.filter(operador=ana, fin__isnull=True).exists()
    turno = AsignacionTurno.objects.get(lote=l1)
    assert turno.motivo_cierre.nombre == MotivoCierreTurno.CIERRE_SUPERVISOR
    assert turno.cerrada_por == admin
    # Desde ese momento, lo que se mida en sus lotes queda «Sin operador asignado».
    despues = timezone.now() + timedelta(seconds=1)
    assert asignaciones.asignacion_vigente(l1.pk, despues) is None
    assert asignaciones.asignacion_vigente(l2.pk, despues) is None


def test_activar_una_cuenta_no_abre_turnos(admin, receta):
    ana = persona(Rol.OPERADOR, "Ana Pérez")
    gestion.crear_lote("L-001", receta, ana, por=admin)
    gestion_usuarios.cambiar_estado(ana, False, por=admin)
    gestion_usuarios.cambiar_estado(ana, True, por=admin)
    assert not AsignacionTurno.objects.filter(operador=ana, fin__isnull=True).exists()
