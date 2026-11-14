"""Datos de apoyo para las pruebas de monitoreo y alertas.

Si cambian los modelos de inspección (ver LEEME_MODULOS.md), se ajusta solo este archivo.
"""

from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from alertas.servicios import AlertaService
from inspecciones.models import EstadoInspeccion
from inspecciones.servicios_ingesta import calcular_estado
from provisorio.models import Batch, Inspeccion, Lote, Receta
from usuarios.models import Rol, Usuario

CLAVE = "Zx9qLm2vTb"


def crear_usuario(rol, email=None):
    email = email or f"{rol.lower()}@aza.cl"
    return Usuario.objects.create_user(
        email, CLAVE, nombre_completo=f"{rol} Prueba", rol=Rol.objects.get(nombre=rol)
    )


def crear_lote(codigo="L-001", receta=None, estado=Lote.Estado.ABIERTO):
    receta = receta or Receta.objects.get_or_create(
        codigo="R-06", defaults={"nombre": "Alambrón 6 mm", "limite_min": 170, "limite_max": 190}
    )[0]
    lote = Lote.objects.create(codigo=codigo, receta=receta, estado=estado)
    batch = Batch.objects.create(lote=lote, codigo_externo=f"B-{codigo}")
    return lote, batch


def crear_inspeccion(batch, angulo, *, minutos_atras=0, con_receta=True, id_externo=None):
    """Crea una inspección como lo haría la ingesta: estado + snapshot + alerta."""
    receta = batch.lote.receta
    angulo = Decimal(str(angulo))
    if con_receta:
        limites = (receta.limite_min, receta.limite_max, AlertaService.obtener_umbral())
    else:
        receta, limites = None, (None, None, None)
    # El estado lo decide la función real de ingesta y se guarda como registro del catálogo.
    estado = EstadoInspeccion.objects.get(nombre=calcular_estado(angulo, limites[0], limites[1]))
    n = Inspeccion.objects.count() + 1
    inspeccion = Inspeccion.objects.create(
        batch=batch, id_externo=id_externo or f"CAP-{n:04d}", receta=receta,
        angulo=angulo, estado=estado,
        capturada_en=timezone.now() - timedelta(minutes=minutos_atras),
        limite_min_aplicado=limites[0], limite_max_aplicado=limites[1], umbral_aplicado=limites[2],
    )
    AlertaService.evaluar(inspeccion)
    return inspeccion
