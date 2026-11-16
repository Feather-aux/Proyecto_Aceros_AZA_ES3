"""Consultas de lectura de monitoreo, historial y alertas.

CAMPOS DE INSPECCION: aquí y en presentacion.py aparecen los nombres de campos
de Inspeccion, Batch, Lote y Receta. Si Tomás usa otros, se ajustan en estos archivos.
"""

from aceros_aza.fechas import filtro_por_dias
from alertas.models import Alerta

from .origen import EstadoInspeccion, EstadoLote, Inspeccion, Lote, Receta

ABIERTO = EstadoLote.ABIERTO


def _base():
    return Inspeccion.objects.select_related("batch__lote", "receta", "estado", "alerta__severidad", "operador")


def lotes_abiertos():
    return Lote.objects.filter(estado__nombre=ABIERTO).order_by("codigo")


def todos_los_lotes():
    return Lote.objects.order_by("codigo")


def todos_los_estados():
    return EstadoInspeccion.objects.order_by("id")


def todas_las_recetas():
    return Receta.objects.order_by("codigo")


def ultima_inspeccion(lote=None):
    """Resultado más reciente de los lotes abiertos (o de uno en particular). CU-03."""
    consulta = _base().filter(batch__lote__estado__nombre=ABIERTO)
    if lote is not None:
        consulta = consulta.filter(batch__lote=lote)
    return consulta.order_by("-capturada_en", "-id").first()


def todos_los_operadores():
    """Operadores para el filtro del historial (también los inactivos: tienen inspecciones históricas)."""
    from usuarios.models import Rol, Usuario

    return Usuario.objects.filter(rol__nombre=Rol.OPERADOR).order_by("nombre_completo")


def historial(*, desde=None, hasta=None, lote=None, receta=None, estado=None, operador=None, rango=None):
    """Inspecciones filtradas, de la más reciente a la más antigua. CU-05 / RF-14.

    desde/hasta son fechas (días en hora de Santiago, ambos inclusive);
    rango es una tupla (inicio, fin) de datetimes, p. ej. el turno actual.
    """
    # Rango de instantes y no capturada_en__date: así PostgreSQL usa idx_insp_capturada (RNF-05).
    consulta = _base().filter(**filtro_por_dias("capturada_en", desde, hasta))
    if lote:
        consulta = consulta.filter(batch__lote=lote)
    if receta:
        consulta = consulta.filter(receta=receta)
    if estado:  # un EstadoInspeccion
        consulta = consulta.filter(estado=estado)
    if operador:  # SC-01: inspecciones atribuidas a ese operador (usa idx_insp_operador_fecha)
        consulta = consulta.filter(operador=operador)
    if rango:
        consulta = consulta.filter(capturada_en__gte=rango[0], capturada_en__lt=rango[1])
    return consulta.order_by("-capturada_en", "-id")


def inspeccion_por_id(pk, rango=None):
    """Una inspección, o None si no existe o está fuera del rango permitido."""
    consulta = _base().select_related("asignacion").filter(pk=pk)
    if rango:
        consulta = consulta.filter(capturada_en__gte=rango[0], capturada_en__lt=rango[1])
    return consulta.first()


def alertas_con_contexto(rango=None):
    """Alertas con su inspección cargada (sin consultas extra al listar)."""
    consulta = Alerta.objects.select_related(
        "severidad", "inspeccion__batch__lote", "inspeccion__receta", "inspeccion__estado", "visualizada_por"
    )
    if rango:
        consulta = consulta.filter(
            inspeccion__capturada_en__gte=rango[0], inspeccion__capturada_en__lt=rango[1]
        )
    return consulta
