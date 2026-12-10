"""Matriz de permisos sobre las rutas reales del sistema (ES2 §6.2 y §7.2.2 · RF-04 · RNF-03).

Cada ruta del proyecto aparece en MATRIZ con los roles que pueden usarla. Las pruebas recorren
cada ruta con cada rol y exigen 403 a quien no está en la lista, y una respuesta normal a quien sí.
Si alguien agrega una ruta y no la anota aquí, falla test_toda_ruta_esta_en_la_matriz: así ninguna
pantalla nueva queda abierta sin que el equipo decida quién la usa. La tabla legible está en
docs/matriz_rbac.md.
"""

from datetime import timedelta

import pytest
from django.urls import URLPattern, URLResolver, get_resolver, reverse
from django.utils import timezone

from inspecciones.models import CapturaInspeccion
from produccion.models import AsignacionTurno
from recetas.models import Receta
from tests.datos_monitoreo import crear_inspeccion, crear_lote
from usuarios import recuperacion
from usuarios.models import Rol, Usuario

pytestmark = pytest.mark.django_db

OPE, SUP, ADM = Rol.OPERADOR, Rol.SUPERVISOR, Rol.ADMINISTRADOR
TODOS = {OPE, SUP, ADM}
SUPERVISION = {SUP, ADM}
SOLO_ADMIN = {ADM}
PUBLICA = "pública"  # sin sesión: acceso y recuperación de contraseña
TOKEN = "token"      # solo el sistema de captura, con su token de ingesta (CU-13)

# nombre de la ruta: (método, quién la usa, objeto de la URL o None)
MATRIZ = {
    # Salud de la aplicación (Health check de Azure, M0)
    "salud": ("GET", PUBLICA, None),
    # Acceso (CU-01, CU-02)
    "login": ("GET", PUBLICA, None),
    "logout": ("POST", PUBLICA, None),
    "recuperar": ("GET", PUBLICA, None),
    "recuperacion_enviada": ("GET", PUBLICA, None),
    "restablecer": ("GET", PUBLICA, "token"),
    "inicio": ("GET", TODOS, None),
    "cambiar_mi_contrasena": ("GET", TODOS, None),
    # Monitoreo, historial y alertas (CU-03, CU-04, CU-05, CU-12)
    "monitoreo:en_curso": ("GET", TODOS, None),
    "monitoreo:ultimo_json": ("GET", TODOS, None),
    "monitoreo:historial": ("GET", TODOS, None),
    "monitoreo:detalle": ("GET", TODOS, "inspeccion"),
    "monitoreo:captura": ("GET", TODOS, "inspeccion"),        # Robotic Systems: foto de la captura
    "alertas:lista": ("GET", TODOS, None),
    "alertas:visualizar": ("POST", TODOS, "alerta"),
    "alertas:umbral": ("GET", SUPERVISION, None),
    # Turnos del operador (SC-01: CU-16 y CU-17)
    "produccion:tomar_turno": ("POST", TODOS, "lote"),
    "produccion:entregar_turno": ("POST", TODOS, "turno"),
    "produccion:asignar_turno": ("POST", SUPERVISION, "lote"),
    "produccion:turnos": ("GET", SUPERVISION, None),
    "produccion:turno_retroactivo": ("GET", SUPERVISION, None),
    # Trazabilidad, indicadores y exportación (CU-06 a CU-09). Trazabilidad: D-17
    "reportes:trazabilidad": ("GET", SUPERVISION, None),
    "reportes:trazabilidad_lote": ("GET", SUPERVISION, "lote"),
    "reportes:indicadores": ("GET", SUPERVISION, None),
    "reportes:mis_indicadores": ("GET", {OPE}, None),  # HU16: el Operador ve solo lo suyo
    "reportes:comparar": ("GET", SUPERVISION, None),
    "reportes:comparar_operadores": ("GET", SUPERVISION, None),
    "reportes:exportar_csv": ("GET", SUPERVISION, None),
    "reportes:exportar_pdf": ("GET", SUPERVISION, None),
    "reportes:exportar_operadores_csv": ("GET", SUPERVISION, None),
    # Administración (CU-10, CU-11, CU-14, RF-20)
    "lista_usuarios": ("GET", SOLO_ADMIN, None),
    "crear_usuario": ("GET", SOLO_ADMIN, None),
    "editar_usuario": ("GET", SOLO_ADMIN, "usuario"),
    "cambiar_estado_usuario": ("POST", SOLO_ADMIN, "usuario"),
    "asignar_contrasena": ("GET", SOLO_ADMIN, "usuario"),
    "politica_acceso": ("GET", SOLO_ADMIN, None),
    "politica_usuario": ("GET", SOLO_ADMIN, "usuario"),
    "seguridad_acceso": ("GET", SUPERVISION, None),          # Robotic Systems: avisos y desbloqueo rápido
    "desbloquear_usuario": ("POST", SUPERVISION, "usuario"),
    "acerca": ("GET", PUBLICA, None),                         # Robotic Systems: versión y autoría
    "captcha": ("GET", PUBLICA, None),                        # Robotic Systems: CAPTCHA del login
    "recetas:lista": ("GET", SOLO_ADMIN, None),
    "recetas:crear": ("GET", SOLO_ADMIN, None),
    "recetas:editar": ("GET", SOLO_ADMIN, "receta"),
    "recetas:estado": ("POST", SOLO_ADMIN, "receta"),
    "produccion:lista": ("GET", SOLO_ADMIN, None),
    "produccion:crear": ("GET", SOLO_ADMIN, None),
    "produccion:detalle": ("GET", SOLO_ADMIN, "lote"),
    "produccion:cerrar": ("POST", SOLO_ADMIN, "lote"),
    "produccion:eliminar": ("POST", SOLO_ADMIN, "lote"),
    "auditoria:lista": ("GET", SOLO_ADMIN, None),
    # Ingesta (CU-13)
    "api:ingesta": ("POST", TOKEN, None),
}

CON_SESION = sorted(nombre for nombre, (_, quien, _) in MATRIZ.items() if isinstance(quien, set))


def rutas_del_proyecto(patrones=None, espacio=None):
    """Nombres de todas las rutas del proyecto (con su espacio de nombres, p. ej. 'recetas:lista')."""
    for patron in get_resolver().url_patterns if patrones is None else patrones:
        if isinstance(patron, URLResolver):
            yield from rutas_del_proyecto(patron.url_patterns, patron.namespace or espacio)
        elif isinstance(patron, URLPattern) and patron.name:
            yield f"{espacio}:{patron.name}" if espacio else patron.name


def usuario(rol, email):
    """Sin contraseña: las pruebas entran con force_login, y así no se calcula el hash (más rápido)."""
    return Usuario.objects.create_user(email, None, nombre_completo=f"{rol} Prueba",
                                       rol=Rol.objects.get(nombre=rol))


@pytest.fixture
def planta():
    """Un objeto de cada tipo que piden las URL. La inspección y su alerta son del turno de la operadora."""
    operadora = usuario(OPE, "ana@aza.cl")
    lote, batch = crear_lote()
    turno = AsignacionTurno.objects.create(lote=lote, operador=operadora, abierta_por=operadora,
                                           inicio=timezone.now() - timedelta(hours=1))
    inspeccion = crear_inspeccion(batch, 195)  # 195° está fuera de 170-190: crea una alerta
    inspeccion.asignacion, inspeccion.operador = turno, operadora
    inspeccion.save(update_fields=["asignacion", "operador"])
    CapturaInspeccion.objects.create(inspeccion=inspeccion, imagen=b"\x89PNG", tipo="image/png",
                                     ancho=1, alto=1, peso_bytes=4)  # Robotic Systems: foto de la captura
    return {
        OPE: operadora, SUP: usuario(SUP, "sup@aza.cl"), ADM: usuario(ADM, "adm@aza.cl"),
        "usuario": operadora, "lote": lote, "turno": turno, "inspeccion": inspeccion,
        "alerta": inspeccion.alerta, "receta": Receta.objects.get(),
        "token": recuperacion.crear_token(operadora),  # enlace de recuperación vigente (CU-02)
    }


def pedir(client, nombre, planta):
    """Pide la ruta con su método y, si la URL lleva un número o un token, con el del objeto de prueba."""
    metodo, _, objeto = MATRIZ[nombre]
    if objeto is None:
        argumentos = []
    elif objeto == "token":
        argumentos = [planta["token"]]
    else:
        argumentos = [planta[objeto].pk]
    url = reverse(nombre, args=argumentos)
    return client.post(url) if metodo == "POST" else client.get(url)


# ---------- La matriz está completa ----------

def test_toda_ruta_esta_en_la_matriz():
    """Una ruta nueva sin anotar falla aquí: hay que decidir quién la usa antes de publicarla."""
    rutas = set(rutas_del_proyecto())
    assert sorted(rutas - set(MATRIZ)) == [], "Rutas sin anotar en MATRIZ"
    assert sorted(set(MATRIZ) - rutas) == [], "Rutas de MATRIZ que ya no existen"


# ---------- Cada rol, en cada ruta ----------

@pytest.mark.parametrize("rol", [OPE, SUP, ADM])
@pytest.mark.parametrize("nombre", CON_SESION)
def test_cada_rol_entra_solo_donde_la_matriz_lo_permite(client, planta, nombre, rol):
    """CP-23 y CP-24: sin el rol, 403. Con el rol, la página responde (o redirige, tras un POST)."""
    client.force_login(planta[rol])
    respuesta = pedir(client, nombre, planta)
    if rol in MATRIZ[nombre][1]:
        assert respuesta.status_code in (200, 302), f"{rol} debería poder usar {nombre}"
        assert "/accounts/login/" not in respuesta.get("Location", "")
    else:
        assert respuesta.status_code == 403, f"{rol} no debería poder usar {nombre}"


@pytest.mark.parametrize("nombre", CON_SESION)
def test_sin_sesion_toda_ruta_privada_lleva_al_login(client, planta, nombre):
    """CP-25: sin sesión no se ve nada; se va al acceso y, después de entrar, de vuelta a la página."""
    respuesta = pedir(client, nombre, planta)
    assert respuesta.status_code == 302
    assert respuesta["Location"].startswith("/accounts/login/?next=")


@pytest.mark.parametrize("nombre", sorted(n for n, (_, quien, _) in MATRIZ.items() if quien == PUBLICA))
def test_las_rutas_publicas_no_piden_sesion(client, planta, nombre):
    respuesta = pedir(client, nombre, planta)
    assert respuesta.status_code in (200, 302)
    assert "/accounts/login/?next=" not in respuesta.get("Location", "")


# ---------- Filas especiales de la matriz ----------

def test_la_api_de_ingesta_no_acepta_la_sesion_web(client, planta):
    """CU-13: solo el sistema de captura, con su token. Ni el Administrador entra con su sesión."""
    client.force_login(planta[ADM])
    respuesta = client.post(reverse("api:ingesta"), {}, content_type="application/json")
    assert respuesta.status_code in (401, 403)


def test_nadie_modifica_la_auditoria_por_la_web(client, planta):
    """Última fila de ES2 §6.2 (RN-08): la auditoría es de solo lectura, incluso para el Administrador."""
    client.force_login(planta[ADM])
    assert client.post(reverse("auditoria:lista")).status_code == 405


def test_un_usuario_desactivado_pierde_el_acceso_aunque_tenga_la_sesion_abierta(client, planta):
    """CP-26: el Administrador lo desactiva y, en su próxima petición, el Supervisor vuelve al acceso."""
    client.force_login(planta[SUP])
    assert client.get(reverse("alertas:umbral")).status_code == 200

    administrador = type(client)()
    administrador.force_login(planta[ADM])
    administrador.post(reverse("cambiar_estado_usuario", args=[planta[SUP].pk]))

    assert client.get(reverse("alertas:umbral")).status_code == 302
