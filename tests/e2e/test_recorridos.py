"""Recorridos de punta a punta por perfil (observación 5 del docente, ES3).

Cada prueba usa la interfaz real en un navegador: escribe en los campos, presiona botones y lee lo que
aparece en pantalla. Cubren acceso, administración, monitoreo, trazabilidad y gestión.
"""

import json
import re
import time
import urllib.request

import pytest
from django.core import mail
from playwright.sync_api import expect

from tests.e2e.conftest import confirmar, entrar

NUEVA = "Acero2026Planta"


# ---------- Acceso (CU-01, CU-02, RS-2) ----------

def test_credenciales_malas_y_luego_buenas_llevan_al_monitoreo(page, live_server, planta):
    entrar(page, live_server, "ana@aza.cl", "incorrecta")
    expect(page.get_by_text("Credenciales incorrectas.")).to_be_visible()

    entrar(page, live_server, "ana@aza.cl")
    expect(page).to_have_url(re.compile(r"/monitoreo/$"))           # el Operador entra directo (Obs. 13)
    expect(page.get_by_text("Ana Pérez").first).to_be_visible()


def test_el_bloqueo_sigue_la_politica_que_fija_el_administrador(page, live_server, planta):
    entrar(page, live_server, "gustavo@aza.cl")
    page.get_by_role("link", name="Política de acceso").first.click()
    page.get_by_label("Intentos fallidos permitidos").fill("3")
    page.get_by_role("button", name="Guardar política").click()
    confirmar(page)
    expect(page.get_by_text("Se guardó la política de acceso")).to_be_visible()
    page.get_by_role("button", name="Cerrar sesión").click()

    for _ in range(3):
        entrar(page, live_server, "ana@aza.cl", "incorrecta")
    expect(page.get_by_text("Cuenta bloqueada temporalmente")).to_be_visible()


def test_recuperacion_de_contrasena_de_punta_a_punta(page, live_server, planta):
    page.goto(f"{live_server.url}/accounts/login/")
    page.get_by_role("link", name="¿Olvidó su contraseña?").click()
    page.get_by_label("Correo institucional").fill("ana@aza.cl")
    page.get_by_role("button", name="Enviar enlace").click()

    assert len(mail.outbox) == 1                                   # el correo salió (en pruebas, a la memoria)
    enlace = re.search(r"https?://\S+/accounts/recuperar/\S+/", mail.outbox[0].body).group(0)
    page.goto(enlace)
    page.get_by_label("Nueva contraseña", exact=True).fill(NUEVA)
    page.get_by_label("Repite la nueva contraseña").fill(NUEVA)
    page.get_by_role("button", name="Guardar contraseña").click()
    expect(page.get_by_text("Tu contraseña fue actualizada")).to_be_visible()

    entrar(page, live_server, "ana@aza.cl", NUEVA)
    expect(page).to_have_url(re.compile(r"/monitoreo/$"))
    page.goto(enlace)                                              # el enlace sirve una sola vez
    expect(page.get_by_role("heading", name="El enlace no es válido")).to_be_visible()


# ---------- Administración (CU-11, SC-01) ----------

def test_el_administrador_crea_una_cuenta_y_la_persona_cambia_su_clave(page, live_server, planta):
    entrar(page, live_server, "gustavo@aza.cl")
    page.goto(f"{live_server.url}/usuarios/nuevo/")
    page.get_by_label("Nombre completo").fill("Luis Mora")
    page.get_by_label("Correo institucional").fill("luis@aza.cl")
    page.get_by_label("Rol").select_option(label="Operador")
    page.locator("#id_password1").fill(NUEVA)
    page.locator("#id_password2").fill(NUEVA)
    page.get_by_role("button", name=re.compile("Crear")).click()
    expect(page.get_by_text("Cuenta luis@aza.cl creada")).to_be_visible()
    page.get_by_role("button", name="Cerrar sesión").click()

    entrar(page, live_server, "luis@aza.cl", NUEVA)
    expect(page).to_have_url(re.compile(r"/accounts/cambiar-contrasena/"))   # SC-01: debe cambiarla


# ---------- Monitoreo (CU-03, RF-11) ----------

def _enviar_inspeccion(live_server, token, angulo, id_externo):
    """Lo que haría la cámara: POST a la API de ingesta con su token."""
    cuerpo = json.dumps({"idExterno": id_externo, "codigoLote": "L-001", "codigoBatch": "B-1",
                         "anguloGrados": angulo, "timestampCaptura": time.strftime("%Y-%m-%dT%H:%M:%S%z")})
    peticion = urllib.request.Request(f"{live_server.url}/api/v1/inspecciones", data=cuerpo.encode(),
                                      headers={"Authorization": f"Token {token}",
                                               "Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(peticion, timeout=10) as respuesta:  # nosec B310: URL del servidor de pruebas
        assert respuesta.status == 201


def test_el_monitoreo_muestra_la_inspeccion_nueva_en_menos_de_3_segundos(page, live_server, planta):
    entrar(page, live_server, "ana@aza.cl")
    page.get_by_role("button", name="Tomar el lote").click()
    confirmar(page)
    expect(page.get_by_text("Tú")).to_be_visible()

    _enviar_inspeccion(live_server, planta["token"], 181.25, "E2E-1")
    inicio = time.monotonic()
    expect(page.locator('[data-campo="angulo"]')).to_contain_text("181,25", timeout=3000)   # RF-11
    assert time.monotonic() - inicio < 3

    _enviar_inspeccion(live_server, planta["token"], 195, "E2E-2")                      # fuera de 170–190
    expect(page.locator('[data-campo="estado"]')).to_contain_text("Rechazado", timeout=3000)


# ---------- Trazabilidad (CU-08, D-17) ----------

def test_el_supervisor_reconstruye_el_lote_y_el_operador_no_entra(page, live_server, planta):
    _enviar_inspeccion(live_server, planta["token"], 180, "E2E-T1")
    lote = planta["lote"].pk

    entrar(page, live_server, "sofia@aza.cl")
    page.goto(f"{live_server.url}/reportes/trazabilidad/{lote}/")
    expect(page.get_by_text("Lote L-001", exact=True)).to_be_visible()
    expect(page.locator("main").get_by_text(re.compile(r"180,00")).first).to_be_visible()
    page.get_by_role("button", name="Cerrar sesión").click()

    entrar(page, live_server, "ana@aza.cl")
    respuesta = page.goto(f"{live_server.url}/reportes/trazabilidad/{lote}/")
    assert respuesta.status == 403


# ---------- Gestión (CU-10, CU-14, HU06, HU16) ----------

def test_el_administrador_crea_una_receta_y_abre_un_lote_con_ella(page, live_server, planta):
    entrar(page, live_server, "gustavo@aza.cl")
    page.goto(f"{live_server.url}/recetas/nueva/")
    page.get_by_label("Código").fill("R-08")
    page.get_by_label("Espesor (mm)").fill("8")
    page.get_by_label("Materialidad").fill("SAE 1010")
    page.get_by_label("Límite mínimo (°)").fill("160")
    page.get_by_label("Límite máximo (°)").fill("185")
    page.get_by_label("Ángulo ideal de salida (°)").fill("172.5")
    page.get_by_label("Rendimiento (km por palanquilla)").fill("6")
    page.get_by_role("button", name="Crear receta").click()
    expect(page.get_by_text("R-08").first).to_be_visible()

    page.goto(f"{live_server.url}/lotes/nuevo/")
    page.get_by_label("Código del lote").fill("L-002")
    valor = page.locator("#id_receta option", has_text="R-08").get_attribute("value")
    page.get_by_label("Receta").select_option(valor)
    page.get_by_role("button", name="Abrir lote").click()
    expect(page.get_by_text("L-002").first).to_be_visible()


def test_el_supervisor_ve_los_graficos_de_evolucion(page, live_server, planta):
    for n, angulo in enumerate([180, 182, 195]):
        _enviar_inspeccion(live_server, planta["token"], angulo, f"E2E-G{n}")

    entrar(page, live_server, "sofia@aza.cl")
    page.goto(f"{live_server.url}/reportes/indicadores/")
    for lienzo in ("grafico-evolucion-angulo", "grafico-evolucion-tasa"):
        expect(page.locator(f"#{lienzo}")).to_be_visible()
        dibujado = page.evaluate(f"() => !!Chart.getChart(document.getElementById('{lienzo}'))")
        assert dibujado, f"Chart.js no dibujó {lienzo}"


@pytest.mark.parametrize("ancho, alto", [(1366, 900), (390, 844)])   # escritorio y teléfono
def test_el_operador_ve_sus_indicadores(page, live_server, planta, ancho, alto):
    page.set_viewport_size({"width": ancho, "height": alto})
    entrar(page, live_server, "ana@aza.cl")
    page.get_by_role("button", name="Tomar el lote").click()
    confirmar(page)
    expect(page.get_by_text("Tú")).to_be_visible()   # espera a que el turno quede registrado antes de seguir
    _enviar_inspeccion(live_server, planta["token"], 181, "E2E-M1")

    page.goto(f"{live_server.url}/reportes/mis-indicadores/")
    expect(page.get_by_role("heading", name="Mis indicadores")).to_be_visible()
    expect(page.get_by_text(re.compile(r"^Lote L-001 · a cargo desde"))).to_be_visible()
