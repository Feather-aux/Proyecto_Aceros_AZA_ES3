"""Visualización dual en tiempo real (retroalimentación escrita de Robotic Systems, 9-12-2026).

«Mostrar simultáneamente en la pantalla principal la foto/captura en tiempo real del alambrón y el gráfico
del ángulo de salida, junto con los datos de producción como el ángulo en grados».
- La API acepta la foto como campo opcional `imagenBase64` y la valida.
- El monitoreo entrega la URL de la foto y la serie del gráfico en cada refresco.
- El simulador puede enviar una foto sintética.
"""

import base64
import io
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from django.utils import timezone
from PIL import Image

from inspecciones.capturas import MAXIMO_BYTES, CapturaInvalida, decodificar
from inspecciones.models import CapturaInspeccion, Inspeccion
from inspecciones.servicios_tokens import crear_token
from produccion import asignaciones
from produccion.models import Lote
from recetas.models import Receta
from simulador.generador import ConfiguracionGenerador, Generador
from usuarios.models import Rol, Usuario

pytestmark = pytest.mark.django_db

API = "/api/v1/inspecciones"


def imagen(formato="JPEG", tamano=(64, 48)):
    salida = io.BytesIO()
    Image.new("RGB", tamano, (200, 80, 20)).save(salida, format=formato)
    return salida.getvalue()


def b64(contenido):
    return base64.b64encode(contenido).decode()


@pytest.fixture
def planta():
    receta = Receta.objects.create(codigo="R-06", espesor_mm=6, materialidad="SAE 1008", limite_min=Decimal("170"),
                                   limite_max=Decimal("190"), angulo_ideal=Decimal("181"))
    lote = Lote.objects.create(codigo="L-001", receta=receta, fecha_inicio=timezone.now())
    operador = Usuario.objects.create_user("ana@aza.cl", "Zx9qLm2vTb", nombre_completo="Ana Pérez",
                                           rol=Rol.objects.get(nombre=Rol.OPERADOR))
    supervisor = Usuario.objects.create_user("sofia@aza.cl", "Zx9qLm2vTb", nombre_completo="Sofía Rojas",
                                             rol=Rol.objects.get(nombre=Rol.SUPERVISOR))
    return {"lote": lote, "operador": operador, "supervisor": supervisor, "token": crear_token("Prueba")[1]}


def enviar(client, token, n, angulo=180, imagen_base64=None, lote="L-001"):
    cuerpo = {"idExterno": f"I-{n}", "codigoLote": lote, "codigoBatch": f"B-{n}", "anguloGrados": angulo,
              "timestampCaptura": (datetime.now(UTC) + timedelta(seconds=n)).isoformat()}
    if imagen_base64 is not None:
        cuerpo["imagenBase64"] = imagen_base64
    return client.post(API, cuerpo, content_type="application/json", HTTP_AUTHORIZATION=f"Token {token}")


# ---------- Validación de la foto ----------

@pytest.mark.parametrize("formato, tipo", [("JPEG", "image/jpeg"), ("PNG", "image/png")])
def test_jpeg_y_png_se_aceptan(formato, tipo):
    contenido, mime, ancho, alto = decodificar(b64(imagen(formato)))
    assert (mime, ancho, alto) == (tipo, 64, 48)
    assert contenido.startswith(b"\xff\xd8" if formato == "JPEG" else b"\x89PNG")


def test_se_acepta_una_data_url():
    assert decodificar("data:image/jpeg;base64," + b64(imagen()))[1] == "image/jpeg"


@pytest.mark.parametrize("texto, mensaje", [
    ("%%%no-es-base64%%%", "base64"),
    (b64(b"solo texto, no imagen"), "no es una imagen"),
    (b64(imagen("GIF")), "JPEG o PNG"),
    (b64(imagen()[:40]), "no es una imagen"),             # archivo truncado
])
def test_contenido_invalido_se_rechaza(texto, mensaje):
    with pytest.raises(CapturaInvalida, match=mensaje):
        decodificar(texto)


def test_una_imagen_muy_pesada_se_rechaza():
    with pytest.raises(CapturaInvalida, match="máximo es 500 KB"):
        decodificar(b64(b"\xff\xd8" + b"0" * MAXIMO_BYTES))


# ---------- API de ingesta ----------

def test_la_api_guarda_la_foto_junto_con_la_inspeccion(client, planta):
    respuesta = enviar(client, planta["token"], 1, imagen_base64=b64(imagen()))
    assert respuesta.status_code == 201
    assert respuesta.json()["conImagen"] is True
    captura = CapturaInspeccion.objects.get()
    assert (captura.tipo, captura.ancho, captura.alto) == ("image/jpeg", 64, 48)


def test_sin_foto_la_api_funciona_igual(client, planta):
    respuesta = enviar(client, planta["token"], 1)
    assert respuesta.status_code == 201 and respuesta.json()["conImagen"] is False
    assert not CapturaInspeccion.objects.exists()


def test_una_foto_invalida_rechaza_todo_el_envio(client, planta):
    respuesta = enviar(client, planta["token"], 1, imagen_base64=b64(b"no es imagen"))
    assert respuesta.status_code == 400
    assert "imagenBase64" in respuesta.json()
    assert not Inspeccion.objects.exists()            # ni la inspección: el sistema de captura debe reenviar


# ---------- Monitoreo ----------

def test_el_refresco_trae_la_foto_y_la_serie_del_grafico(client, planta):
    for n, angulo in enumerate([180, 195, 182], start=1):
        enviar(client, planta["token"], n, angulo, imagen_base64=b64(imagen()) if n == 3 else None)
    client.force_login(planta["supervisor"])

    datos = client.get("/monitoreo/ultimo/").json()

    ultima = Inspeccion.objects.order_by("-capturada_en").first()
    assert datos["captura_url"] == f"/monitoreo/captura/{ultima.pk}/"
    assert datos["grafico"]["angulos"] == [180.0, 195.0, 182.0]           # del más antiguo al más nuevo
    assert datos["grafico"]["estados"] == ["Aprobado", "Rechazado", "Aprobado"]
    assert (datos["grafico"]["minimo"], datos["grafico"]["maximo"], datos["grafico"]["ideal"]) == (170, 190, 181)


def test_el_grafico_muestra_como_maximo_30_puntos(client, planta):
    for n in range(1, 35):
        enviar(client, planta["token"], n)
    client.force_login(planta["supervisor"])
    assert len(client.get("/monitoreo/ultimo/").json()["grafico"]["angulos"]) == 30


def test_la_pantalla_tiene_foto_grafico_y_datos(client, planta):
    enviar(client, planta["token"], 1, imagen_base64=b64(imagen()))
    client.force_login(planta["operador"])
    html = client.get("/monitoreo/").content.decode()
    assert 'id="captura-imagen"' in html and 'src="/monitoreo/captura/' in html
    assert 'id="grafico-en-vivo"' in html and 'id="datos-grafico-en-vivo"' in html
    assert 'data-campo="angulo"' in html


def test_sin_foto_la_pantalla_lo_dice(client, planta):
    enviar(client, planta["token"], 1)
    client.force_login(planta["operador"])
    assert "no envió foto para este resultado" in client.get("/monitoreo/").content.decode()


def test_la_foto_se_entrega_con_su_tipo(client, planta):
    enviar(client, planta["token"], 1, imagen_base64=b64(imagen("PNG")))
    client.force_login(planta["operador"])      # lote abierto: el operador la ve, como en el monitoreo
    respuesta = client.get(f"/monitoreo/captura/{Inspeccion.objects.get().pk}/")
    assert respuesta.status_code == 200
    assert respuesta["Content-Type"] == "image/png" and respuesta.content.startswith(b"\x89PNG")
    assert "private" in respuesta["Cache-Control"]


def test_el_operador_no_ve_fotos_de_lotes_cerrados_ajenos(client, planta):
    enviar(client, planta["token"], 1, imagen_base64=b64(imagen()))
    inspeccion = Inspeccion.objects.get()
    from produccion.gestion import cerrar_lote
    cerrar_lote(planta["lote"], por=Usuario.objects.create_superuser("adm@aza.cl", "Zx9qLm2vTb",
                                                                    nombre_completo="Admin"))
    client.force_login(planta["operador"])
    assert client.get(f"/monitoreo/captura/{inspeccion.pk}/").status_code == 404
    client.force_login(planta["supervisor"])
    assert client.get(f"/monitoreo/captura/{inspeccion.pk}/").status_code == 200


def test_sin_sesion_no_hay_foto(client, planta):
    enviar(client, planta["token"], 1, imagen_base64=b64(imagen()))
    respuesta = client.get(f"/monitoreo/captura/{Inspeccion.objects.get().pk}/")
    assert respuesta.status_code == 302 and "/accounts/login/" in respuesta["Location"]


# ---------- Simulador ----------

def test_el_simulador_envia_una_foto_sintetica_valida():
    config = ConfiguracionGenerador(codigo_lote="L-001", limite_min=Decimal(170), limite_max=Decimal(190),
                                    inicio=datetime(2026, 12, 9, 12, tzinfo=UTC), con_imagen=True)
    resultado = Generador(config, semilla=1).siguiente()
    contenido, tipo, ancho, alto = decodificar(resultado["imagenBase64"])   # la misma validación de la API
    assert (tipo, ancho, alto) == ("image/jpeg", 480, 360)
    assert len(contenido) < 60 * 1024


def test_sin_pedirla_el_simulador_no_agrega_foto():
    config = ConfiguracionGenerador(codigo_lote="L-001", limite_min=Decimal(170), limite_max=Decimal(190),
                                    inicio=datetime(2026, 12, 9, 12, tzinfo=UTC))
    assert "imagenBase64" not in Generador(config, semilla=1).siguiente()


def test_el_operador_con_turno_ve_la_foto_de_su_inspeccion(client, planta):
    asignaciones.iniciar_turno(planta["lote"], planta["operador"], por=planta["operador"])
    enviar(client, planta["token"], 1, imagen_base64=b64(imagen()))
    client.force_login(planta["operador"])
    assert client.get(f"/monitoreo/captura/{Inspeccion.objects.get().pk}/").status_code == 200
