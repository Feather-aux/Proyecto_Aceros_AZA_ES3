"""Pruebas de las pantallas de monitoreo, historial y alertas (módulo 5 y 7).

Se simula un navegador. Cubre CP-10 a CP-14, CP-23 (acceso por rol, 403),
CP-25 (sin sesión) y los flujos alternativos de CU-03.
"""


import pytest
from django.utils import timezone

from alertas.models import SeveridadAlerta
from alertas.servicios import AlertaService
from inspecciones.models import EstadoInspeccion
from tests.datos_monitoreo import crear_inspeccion, crear_lote, crear_usuario

pytestmark = pytest.mark.django_db

EN_CURSO = "/monitoreo/"
ULTIMO = "/monitoreo/ultimo/"
HISTORIAL = "/monitoreo/historial/"
ALERTAS = "/alertas/"
UMBRAL = "/alertas/umbral/"


@pytest.fixture
def lote_batch():
    return crear_lote()


@pytest.fixture
def operador(client):
    usuario = crear_usuario("Operador")
    client.force_login(usuario)
    return usuario


@pytest.fixture
def supervisor(client):
    usuario = crear_usuario("Supervisor")
    client.force_login(usuario)
    return usuario


def pagina(respuesta):
    return respuesta.content.decode()


# ---------- Acceso (CP-23, CP-25) ----------

@pytest.mark.parametrize("url", [EN_CURSO, ULTIMO, HISTORIAL, ALERTAS, UMBRAL])
def test_sin_sesion_redirige_al_login(client, url):
    respuesta = client.get(url)
    assert respuesta.status_code == 302
    assert respuesta.url.startswith("/accounts/login/")


def test_operador_no_accede_al_umbral(client, operador):
    assert client.get(UMBRAL).status_code == 403
    assert client.post(UMBRAL, {"umbral": "3"}).status_code == 403


@pytest.mark.parametrize("rol", ["Operador", "Supervisor", "Administrador"])
def test_todos_los_roles_ven_monitoreo_historial_y_alertas(client, rol):
    client.force_login(crear_usuario(rol))
    for url in (EN_CURSO, HISTORIAL, ALERTAS):
        assert client.get(url).status_code == 200


# ---------- Monitoreo en curso (CU-03, CP-13) ----------

def test_sin_inspecciones_muestra_mensaje(client, operador, lote_batch):
    respuesta = client.get(EN_CURSO)
    assert "Sin datos para el lote actual" in pagina(respuesta)
    assert client.get(ULTIMO).json() == {"hay_datos": False}


def test_muestra_la_inspeccion_mas_reciente(client, operador, lote_batch):  # CP-13
    _, batch = lote_batch
    crear_inspeccion(batch, 180, minutos_atras=30)
    crear_inspeccion(batch, 183.5, minutos_atras=1)
    html = pagina(client.get(EN_CURSO))
    assert "183,50°" in html and "Aprobado" in html
    assert "170,00° – 190,00°" in html


def test_ignora_lotes_cerrados(client, operador, lote_batch):
    _, batch_cerrado = crear_lote("L-009", estado="Cerrado")
    crear_inspeccion(batch_cerrado, 181.1)
    assert "Sin datos para el lote actual" in pagina(client.get(EN_CURSO))


def test_inspeccion_sin_receta_se_etiqueta_gris(client, operador, lote_batch):  # CP-11 / RF-13
    crear_inspeccion(lote_batch[1], 183, con_receta=False)
    html = pagina(client.get(EN_CURSO))
    assert "Sin receta" in html and "text-bg-secondary" in html
    assert "Sin receta asociada" in html


def test_rechazo_muestra_alerta_roja(client, operador, lote_batch):  # CP-10
    crear_inspeccion(lote_batch[1], 195)
    html = pagina(client.get(EN_CURSO))
    assert "text-bg-danger" in html and "alert-danger" in html and "Alerta crítica" in html


def test_cercania_muestra_alerta_amarilla(client, operador, lote_batch):  # CP-12
    crear_inspeccion(lote_batch[1], 189)
    html = pagina(client.get(EN_CURSO))
    assert "text-bg-success" in html and "alert-warning" in html


def test_json_trae_los_campos_para_el_refresco(client, supervisor, lote_batch):
    crear_inspeccion(lote_batch[1], 195)
    datos = client.get(ULTIMO).json()
    assert datos["hay_datos"] is True
    assert datos["angulo"] == "195,00°"
    assert datos["estado"] == "Rechazado" and datos["clase_estado"] == "danger"
    assert datos["alerta"]["clase"] == "danger"
    assert datos["url_detalle"].startswith("/monitoreo/historial/")


def test_json_no_se_guarda_en_cache(client, operador, lote_batch):
    assert "no-store" in client.get(ULTIMO)["Cache-Control"]


def test_filtrar_por_lote(client, operador, lote_batch):
    _, otro = crear_lote("L-002")
    crear_inspeccion(lote_batch[1], 180)
    crear_inspeccion(otro, 175.5)
    lote = lote_batch[0]
    assert "180,00°" in pagina(client.get(f"{EN_CURSO}?lote={lote.pk}"))
    assert client.get(f"{ULTIMO}?lote={lote.pk}").json()["angulo"] == "180,00°"


def test_lote_invalido_se_ignora(client, operador, lote_batch):
    crear_inspeccion(lote_batch[1], 180)
    assert client.get(f"{EN_CURSO}?lote=abc").status_code == 200


# ---------- Historial (CU-05, CP-14) ----------

def test_historial_ordenado_del_mas_reciente(client, supervisor, lote_batch):
    _, batch = lote_batch
    crear_inspeccion(batch, 181, minutos_atras=60)
    crear_inspeccion(batch, 182, minutos_atras=5)
    filas = client.get(HISTORIAL).context["filas"]
    assert [f["angulo"] for f in filas] == ["182,00°", "181,00°"]


def test_filtro_combinado_receta_y_fecha(client, supervisor, lote_batch):  # CP-14
    lote, batch = lote_batch
    crear_lote("L-002", receta=None)  # otro lote con la misma receta R-06
    crear_inspeccion(batch, 181)  # ahora: siempre cae en «hoy», incluso pasada la medianoche
    crear_inspeccion(batch, 182, minutos_atras=60 * 24 * 5)  # hace 5 días
    hoy = timezone.localdate().isoformat()
    respuesta = client.get(HISTORIAL, {"desde": hoy, "hasta": hoy, "receta": lote.receta_id})
    assert [f["angulo"] for f in respuesta.context["filas"]] == ["181,00°"]


def test_filtro_por_estado(client, supervisor, lote_batch):
    _, batch = lote_batch
    crear_inspeccion(batch, 180)
    crear_inspeccion(batch, 195)
    rechazado = EstadoInspeccion.objects.get(nombre=EstadoInspeccion.RECHAZADO)
    filas = client.get(HISTORIAL, {"estado": rechazado.pk}).context["filas"]
    assert [f["estado"] for f in filas] == ["Rechazado"]


def test_filtro_por_lote(client, supervisor, lote_batch):
    lote, batch = lote_batch
    _, otro = crear_lote("L-002")
    crear_inspeccion(batch, 180)
    crear_inspeccion(otro, 175.5)
    filas = client.get(HISTORIAL, {"lote": lote.pk}).context["filas"]
    assert [f["angulo"] for f in filas] == ["180,00°"]


def test_fecha_inicial_posterior_a_la_final_da_error(client, supervisor, lote_batch):
    crear_inspeccion(lote_batch[1], 180)
    respuesta = client.get(HISTORIAL, {"desde": "2026-10-20", "hasta": "2026-10-10"})
    assert "no puede ser posterior" in pagina(respuesta)
    assert respuesta.context["filas"] == []


def test_supervisor_ve_todo_y_puede_acotar_al_turno(client, supervisor, lote_batch):
    _, batch = lote_batch
    crear_inspeccion(batch, 180, minutos_atras=1)
    crear_inspeccion(batch, 181, minutos_atras=60 * 24 * 2)
    assert client.get(HISTORIAL).context["total"] == 2
    assert client.get(HISTORIAL, {"solo_turno": "on"}).context["total"] == 1


def test_operador_sin_turno_no_ve_inspecciones(client, operador, lote_batch):
    """D-16: sin turno en curso, nada. Los demás casos están en test_operador_lo_propio.py."""
    crear_inspeccion(lote_batch[1], 180, minutos_atras=1)
    respuesta = client.get(HISTORIAL)
    assert respuesta.context["total"] == 0
    assert "No tienes un turno en curso" in pagina(respuesta)


def test_historial_pagina_de_a_25(client, supervisor, lote_batch):
    _, batch = lote_batch
    for n in range(30):
        crear_inspeccion(batch, 180, minutos_atras=n)
    assert len(client.get(HISTORIAL).context["filas"]) == 25
    assert len(client.get(HISTORIAL, {"pagina": 2}).context["filas"]) == 5


# ---------- Detalle ----------

def test_detalle_muestra_limites_y_alerta(client, supervisor, lote_batch):
    inspeccion = crear_inspeccion(lote_batch[1], 195)
    html = pagina(client.get(f"{HISTORIAL}{inspeccion.pk}/"))
    assert "195,00°" in html and "170,00° – 190,00°" in html and "Alerta crítica" in html


def test_detalle_inexistente_es_404(client, supervisor):
    assert client.get(f"{HISTORIAL}9999/").status_code == 404


def test_operador_no_abre_detalle_fuera_de_su_turno(client, operador, lote_batch):
    antigua = crear_inspeccion(lote_batch[1], 180, minutos_atras=60 * 24 * 2)
    assert client.get(f"{HISTORIAL}{antigua.pk}/").status_code == 404


def test_volver_externo_se_ignora(client, supervisor, lote_batch):
    inspeccion = crear_inspeccion(lote_batch[1], 180)
    html = pagina(client.get(f"{HISTORIAL}{inspeccion.pk}/?volver=https://sitio-malo.com"))
    assert "sitio-malo" not in html


# ---------- Alertas (CU-04) ----------

def test_lista_muestra_pendientes_por_defecto(client, supervisor, lote_batch):
    _, batch = lote_batch
    pendiente = crear_inspeccion(batch, 195).alerta
    vista = crear_inspeccion(batch, 196).alerta
    AlertaService.visualizar(vista, supervisor)
    filas = client.get(ALERTAS).context["filas"]
    assert [f["alerta"].pk for f in filas] == [pendiente.pk]
    assert client.get(ALERTAS, {"estado": "todas"}).context["total"] == 2


def test_filtro_por_severidad(client, supervisor, lote_batch):
    _, batch = lote_batch
    crear_inspeccion(batch, 195)
    crear_inspeccion(batch, 189)
    filas = client.get(ALERTAS, {"severidad": SeveridadAlerta.ADVERTENCIA}).context["filas"]
    assert [f["alerta"].severidad.nombre for f in filas] == [SeveridadAlerta.ADVERTENCIA]


def test_visualizar_alerta(client, supervisor, lote_batch):
    alerta = crear_inspeccion(lote_batch[1], 195).alerta
    respuesta = client.post(f"{ALERTAS}{alerta.pk}/visualizar/")
    assert respuesta.status_code == 302 and respuesta.url == ALERTAS
    alerta.refresh_from_db()
    assert alerta.visualizada and alerta.visualizada_por == supervisor


def test_visualizar_no_acepta_get(client, operador, lote_batch):
    alerta = crear_inspeccion(lote_batch[1], 195).alerta
    assert client.get(f"{ALERTAS}{alerta.pk}/visualizar/").status_code == 405
    alerta.refresh_from_db()
    assert not alerta.visualizada


def test_visualizar_con_next_externo_se_ignora(client, supervisor, lote_batch):
    alerta = crear_inspeccion(lote_batch[1], 195).alerta
    respuesta = client.post(f"{ALERTAS}{alerta.pk}/visualizar/", {"next": "https://sitio-malo.com"})
    assert respuesta.url == ALERTAS


def test_operador_no_ve_alertas_de_otro_turno(client, operador, lote_batch):
    antigua = crear_inspeccion(lote_batch[1], 195, minutos_atras=60 * 24 * 2).alerta
    assert client.get(ALERTAS).context["total"] == 0
    assert client.post(f"{ALERTAS}{antigua.pk}/visualizar/").status_code == 404


# ---------- Umbral (CU-12, CP-12) ----------

def test_supervisor_cambia_el_umbral(client, supervisor, lote_batch):
    respuesta = client.post(UMBRAL, {"umbral": "4"})
    assert respuesta.status_code == 302
    assert "4,00°" in pagina(client.get(UMBRAL))
    # y rige para la siguiente inspección: 186° queda a 4° del límite
    assert crear_inspeccion(lote_batch[1], 186).alerta.severidad.nombre == SeveridadAlerta.ADVERTENCIA


def test_el_valor_inicial_no_se_muestra_como_un_cambio(client, supervisor):
    """El umbral que carga la migración no tiene autor: la página no inventa un «último cambio»."""
    texto = pagina(client.get(UMBRAL))
    assert "Valor inicial del sistema" in texto
    assert "Último cambio" not in texto
    client.post(UMBRAL, {"umbral": "3"})
    assert f"por {supervisor.nombre_completo}" in pagina(client.get(UMBRAL))


def test_umbral_fuera_de_rango_muestra_error(client, supervisor):
    respuesta = client.post(UMBRAL, {"umbral": "50"})
    assert respuesta.status_code == 200
    assert "entre 0 y 10 grados" in pagina(respuesta)
    assert "2,00°" in pagina(client.get(UMBRAL))


def test_umbral_no_numerico_muestra_error(client, supervisor):
    assert client.post(UMBRAL, {"umbral": "abc"}).status_code == 200
