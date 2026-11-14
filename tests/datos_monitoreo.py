"""Datos de apoyo para las pruebas de monitoreo y alertas.

Si cambian los modelos de inspección (ver LEEME_MODULOS.md), se ajusta solo este archivo.
"""

from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from alertas.servicios import AlertaService
from inspecciones.models import EstadoInspeccion, Inspeccion
from inspecciones.servicios_ingesta import calcular_estado
from produccion.models import Batch, EstadoLote, Lote
from recetas.models import Receta
from usuarios.models import Rol, Usuario

CLAVE = "Zx9qLm2vTb"


def crear_usuario(rol, email=None):
    email = email or f"{rol.lower()}@aza.cl"
    return Usuario.objects.create_user(
        email, CLAVE, nombre_completo=f"{rol} Prueba", rol=Rol.objects.get(nombre=rol)
    )


def crear_lote(codigo="L-001", receta=None, estado=EstadoLote.ABIERTO):
    receta = receta or Receta.objects.get_or_create(
        codigo="R-06",
        defaults={"espesor_mm": 6, "materialidad": "SAE 1008", "limite_min": 170, "limite_max": 190},
    )[0]
    lote = Lote.objects.create(codigo=codigo, receta=receta, estado=EstadoLote.objects.get(nombre=estado))
    batch = Batch.objects.create(lote=lote, codigo_externo=f"B-{codigo}", timestamp_gatillo=timezone.now())
    return lote, batch


def crear_inspeccion(batch, angulo, *, minutos_atras=0, con_receta=True, id_externo=None):
    """Crea una inspección como lo haría la ingesta: estado + snapshot + alerta."""
    receta = batch.lote.receta
    angulo = Decimal(str(angulo))
    umbral = AlertaService.obtener_umbral()  # el modelo real exige siempre el umbral aplicado
    if con_receta:
        limites = (receta.limite_min, receta.limite_max)
    else:
        receta, limites = None, (None, None)
    # El estado lo decide la función real de ingesta y se guarda como registro del catálogo.
    estado = EstadoInspeccion.objects.get(nombre=calcular_estado(angulo, limites[0], limites[1]))
    n = Inspeccion.objects.count() + 1
    inspeccion = Inspeccion.objects.create(
        batch=batch, id_externo=id_externo or f"CAP-{n:04d}", receta=receta,
        angulo_grados=angulo, estado=estado,
        capturada_en=timezone.now() - timedelta(minutes=minutos_atras),
        limite_min_aplicado=limites[0], limite_max_aplicado=limites[1], umbral_aplicado=umbral,
    )
    AlertaService.evaluar(inspeccion)
    return inspeccion
