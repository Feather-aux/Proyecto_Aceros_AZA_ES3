"""Datos de apoyo para las pruebas de trazabilidad, exportación e indicadores (módulos 11 y 12).

Crea los datos como lo haría el sistema real: receta, lote con su batch, inspecciones con la copia
de límites y umbral (RN-02), y la alerta que corresponda (AlertaService.evaluar).
"""

from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from alertas.servicios import AlertaService
from inspecciones.models import EstadoInspeccion, Inspeccion
from produccion.models import Batch, EventoLote, Lote, TipoEventoLote
from recetas.models import Receta
from usuarios.models import Rol, Usuario

SANTIAGO = ZoneInfo("America/Santiago")
CLAVE = "Zx9qLm2vTb"


def momento(texto):
    """'2026-11-10 14:30' -> datetime con hora de Santiago."""
    return datetime.fromisoformat(texto).replace(tzinfo=SANTIAGO)


def crear_usuario(rol, email=None):
    email = email or f"{rol.lower()}@aza.cl"
    return Usuario.objects.create_user(
        email, CLAVE, nombre_completo=f"{rol} Prueba", rol=Rol.objects.get(nombre=rol)
    )


def crear_receta(codigo="R-06", minimo=170, maximo=190):
    return Receta.objects.create(
        codigo=codigo, espesor_mm=Decimal("6.00"), materialidad="SAE 1006",
        limite_min=Decimal(minimo), limite_max=Decimal(maximo),
    )


def crear_lote(codigo="L-001", receta=None, inicio="2026-11-10 08:00"):
    """Devuelve (lote, batch). El turno lo calcula el propio modelo desde la fecha de inicio."""
    receta = receta or Receta.objects.filter(codigo="R-06").first() or crear_receta()
    lote = Lote.objects.create(codigo=codigo, receta=receta, fecha_inicio=momento(inicio))
    batch = Batch.objects.create(lote=lote, codigo_externo=f"B-{codigo}", timestamp_gatillo=momento(inicio))
    return lote, batch


def crear_inspeccion(batch, angulo, cuando, *, con_receta=True, id_externo=None):
    """Una inspección con estado, copia de límites y alerta, como la dejaría la ingesta."""
    angulo = Decimal(str(angulo))
    receta = batch.lote.receta if con_receta else None
    if receta is None:
        nombre, minimo, maximo = EstadoInspeccion.SIN_RECETA, None, None
    else:
        minimo, maximo = receta.limite_min, receta.limite_max
        dentro = minimo <= angulo <= maximo
        nombre = EstadoInspeccion.APROBADO if dentro else EstadoInspeccion.RECHAZADO
    numero = Inspeccion.objects.count() + 1
    inspeccion = Inspeccion.objects.create(
        batch=batch, id_externo=id_externo or f"CAP-{numero:04d}", angulo_grados=angulo,
        estado=EstadoInspeccion.objects.get(nombre=nombre), receta=receta,
        limite_min_aplicado=minimo, limite_max_aplicado=maximo,
        umbral_aplicado=AlertaService.obtener_umbral(),
        capturada_en=momento(cuando) if isinstance(cuando, str) else cuando,
    )
    AlertaService.evaluar(inspeccion)
    return inspeccion


def crear_evento(lote, tipo, cuando, detalle="", usuario=None):
    return EventoLote.objects.create(
        lote=lote, tipo=TipoEventoLote.objects.get(nombre=tipo), detalle=detalle,
        ocurrido_en=momento(cuando), usuario=usuario,
    )
