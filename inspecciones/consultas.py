"""Consultas de lectura de los módulos 11 y 12: trazabilidad de lote e indicadores.

Cubre: CU-06, CU-07, CU-08 · RF-15, RF-16, RF-17, RF-18.
Es solo lectura: nada de aquí crea, cambia ni borra datos (las alertas son inmutables, RN-07).

Definición usada en todos los indicadores (SUPUESTO ACADÉMICO por validar con la contraparte):
    tasa de aprobación = aprobadas / (aprobadas + rechazadas)
Las inspecciones «Sin receta» no se pueden juzgar contra límites, así que no entran en la tasa;
se muestran aparte para que no queden ocultas.
"""

from dataclasses import dataclass
from datetime import datetime, time
from decimal import ROUND_HALF_UP, Decimal

from django.db.models import Avg, Count, Max, Min, Q
from django.db.models.functions import ExtractHour

from aceros_aza.fechas import filtro_por_dias
from alertas.models import Alerta, SeveridadAlerta
from alertas.reglas import formato_grados
from produccion.models import EventoLote, Lote, Turno

from .models import EstadoInspeccion, Inspeccion

SIN_RECETA_TEXTO = "Sin receta asociada"
LIMITE_LOTES = 20  # el dashboard muestra los últimos lotes del período, no cientos


# ---------------------------------------------------------------------------
# Reglas puras (sin base de datos): se prueban solas.
# ---------------------------------------------------------------------------

def tasa_aprobacion(aprobadas, rechazadas):
    """Porcentaje de aprobación con 1 decimal (Decimal), o None si no hubo inspecciones evaluadas."""
    evaluadas = aprobadas + rechazadas
    if evaluadas == 0:
        return None
    return (Decimal(aprobadas) * 100 / evaluadas).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def formato_tasa(tasa):
    """Decimal('66.7') -> '66,7 %'; None -> '—' (coma decimal, como el resto de las pantallas)."""
    if tasa is None:
        return "—"
    return f"{tasa:.1f}".replace(".", ",") + " %"


# ---------------------------------------------------------------------------
# Indicadores (módulo 12)
# ---------------------------------------------------------------------------

def _agregados():
    """Conteos y estadísticas de ángulo que se piden en cada agrupación."""
    ids = dict(EstadoInspeccion.objects.values_list("nombre", "id"))

    def contar(nombre):
        # Se filtra por id y no por nombre: así no hace falta un JOIN a estado_inspeccion.
        return Count("id", filter=Q(estado_id=ids[nombre]))

    return {
        "total": Count("id"),
        "aprobadas": contar(EstadoInspeccion.APROBADO),
        "rechazadas": contar(EstadoInspeccion.RECHAZADO),
        "sin_receta": contar(EstadoInspeccion.SIN_RECETA),
        "angulo_promedio": Avg("angulo_grados"),
        "angulo_minimo": Min("angulo_grados"),
        "angulo_maximo": Max("angulo_grados"),
    }


def _completar(fila):
    """Agrega a una fila de conteos la tasa y los textos para mostrar."""
    fila["evaluadas"] = fila["aprobadas"] + fila["rechazadas"]
    fila["tasa"] = tasa_aprobacion(fila["aprobadas"], fila["rechazadas"])
    fila["tasa_texto"] = formato_tasa(fila["tasa"])
    promedio = fila["angulo_promedio"]
    if promedio is not None:
        fila["angulo_promedio"] = Decimal(str(promedio)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return fila


def _fila_vacia():
    return _completar({
        "total": 0, "aprobadas": 0, "rechazadas": 0, "sin_receta": 0,
        "angulo_promedio": None, "angulo_minimo": None, "angulo_maximo": None,
    })


class IndicadorService:
    """Tasas de aprobación por receta, lote y turno, y comparación de recetas (RF-16, RF-17)."""

    @staticmethod
    def inspecciones(desde=None, hasta=None):
        """Inspecciones del período. desde/hasta son días en hora de Santiago, ambos inclusive.

        Filtra por rango de instantes sobre capturada_en: así PostgreSQL puede usar los índices
        idx_insp_capturada e idx_insp_receta_fecha (RNF-05).
        """
        return Inspeccion.objects.order_by().filter(**filtro_por_dias("capturada_en", desde, hasta))

    @staticmethod
    def conteos(consulta):
        """Totales de cualquier conjunto de inspecciones (p. ej. un historial filtrado)."""
        return _completar(consulta.order_by().aggregate(**_agregados()))

    @staticmethod
    def totales(desde=None, hasta=None):
        return IndicadorService.conteos(IndicadorService.inspecciones(desde, hasta))

    @staticmethod
    def por_receta(desde=None, hasta=None):
        """Una fila por receta (más «Sin receta asociada» si hay inspecciones sin receta), por código."""
        datos = (
            IndicadorService.inspecciones(desde, hasta)
            .values("receta_id", "receta__codigo")
            .annotate(**_agregados())
        )
        filas = []
        for dato in datos:
            codigo = dato.pop("receta__codigo")
            dato["nombre"] = codigo or SIN_RECETA_TEXTO
            filas.append(_completar(dato))
        # Las sin receta al final, igual en PostgreSQL y en cualquier otra base.
        filas.sort(key=lambda f: (f["receta_id"] is None, f["nombre"]))
        return filas

    @staticmethod
    def por_lote(desde=None, hasta=None, limite=LIMITE_LOTES):
        """Una fila por lote, de los más recientes a los más antiguos, hasta `limite` lotes."""
        datos = (
            IndicadorService.inspecciones(desde, hasta)
            .values("batch__lote_id", "batch__lote__codigo", "batch__lote__fecha_inicio",
                    "batch__lote__receta__codigo")
            .annotate(**_agregados())
            .order_by("-batch__lote__fecha_inicio", "-batch__lote_id")[:limite]
        )
        filas = []
        for dato in datos:
            dato["lote_id"] = dato.pop("batch__lote_id")
            dato["nombre"] = dato.pop("batch__lote__codigo")
            dato["fecha_inicio"] = dato.pop("batch__lote__fecha_inicio")
            dato["receta"] = dato.pop("batch__lote__receta__codigo")
            filas.append(_completar(dato))
        return filas

    @staticmethod
    def por_turno(desde=None, hasta=None):
        """Una fila por turno (también los que no tuvieron inspecciones), según la hora de captura.

        El turno de una inspección se deduce de su hora en Santiago con la tabla `turno`
        (no se guarda en la inspección). Se agrupa por hora y luego se juntan las horas de cada turno;
        eso supone que los turnos empiezan y terminan en horas exactas (06:00, 14:00, 22:00).
        """
        por_hora = (
            IndicadorService.inspecciones(desde, hasta)
            .annotate(hora=ExtractHour("capturada_en"))
            .values("hora")
            .annotate(**_agregados())
            .order_by("hora")
        )
        turnos = list(Turno.objects.all())
        acumulado = {turno.pk: {"total": 0, "aprobadas": 0, "rechazadas": 0, "sin_receta": 0,
                                "suma_angulos": Decimal("0"), "angulo_minimo": None, "angulo_maximo": None}
                     for turno in turnos}
        for dato in por_hora:
            turno = next((t for t in turnos if t.incluye(time(dato["hora"]))), None)
            if turno is None:  # no debería pasar: los 3 turnos cubren las 24 horas
                continue
            suma = acumulado[turno.pk]
            for clave in ("total", "aprobadas", "rechazadas", "sin_receta"):
                suma[clave] += dato[clave]
            suma["suma_angulos"] += Decimal(str(dato["angulo_promedio"])) * dato["total"]
            for clave, funcion in (("angulo_minimo", min), ("angulo_maximo", max)):
                actual = suma[clave]
                suma[clave] = dato[clave] if actual is None else funcion(actual, dato[clave])
        filas = []
        for turno in turnos:
            suma = acumulado[turno.pk]
            promedio = suma["suma_angulos"] / suma["total"] if suma["total"] else None
            fila = {"turno_id": turno.pk, "nombre": turno.nombre,
                    "horario": f"{turno.hora_inicio:%H:%M}–{turno.hora_fin:%H:%M}",
                    "total": suma["total"], "aprobadas": suma["aprobadas"],
                    "rechazadas": suma["rechazadas"], "sin_receta": suma["sin_receta"],
                    "angulo_promedio": promedio, "angulo_minimo": suma["angulo_minimo"],
                    "angulo_maximo": suma["angulo_maximo"]}
            filas.append(_completar(fila))
        return filas

    @staticmethod
    def comparar_recetas(recetas, desde=None, hasta=None):
        """Una fila por receta, en el orden recibido; una receta sin inspecciones sale con ceros (CU-07)."""
        recetas = list(recetas)
        datos = (
            IndicadorService.inspecciones(desde, hasta)
            .filter(receta__in=recetas)
            .values("receta_id")
            .annotate(**_agregados())
        )
        por_id = {dato["receta_id"]: dato for dato in datos}
        filas = []
        for receta in recetas:
            fila = _completar(por_id[receta.pk]) if receta.pk in por_id else _fila_vacia()
            fila["receta_id"] = receta.pk
            fila["nombre"] = receta.codigo
            fila["descripcion"] = str(receta)
            fila["limites"] = f"{formato_grados(receta.limite_min)} – {formato_grados(receta.limite_max)}"
            filas.append(fila)
        return filas


# ---------------------------------------------------------------------------
# Trazabilidad de lote (módulo 11)
# ---------------------------------------------------------------------------

MOSTRAR_TODO = "todo"
MOSTRAR_OPCIONES = {
    MOSTRAR_TODO: "Todo",
    "eventos": "Solo eventos",
    "inspecciones": "Solo inspecciones",
    "alertas": "Solo alertas",
}

# Si dos entradas ocurren en el mismo instante, primero el evento, luego la inspección y al final su alerta.
_ORDEN = {"evento": 0, "inspeccion": 1, "alerta": 2}
_CLASE_ESTADO = {
    EstadoInspeccion.APROBADO: "success",
    EstadoInspeccion.RECHAZADO: "danger",
    EstadoInspeccion.SIN_RECETA: "secondary",
}


@dataclass(frozen=True)
class Entrada:
    """Una línea de la línea de tiempo del lote."""

    momento: datetime
    tipo: str            # "evento", "inspeccion" o "alerta"
    titulo: str
    detalle: str
    clase: str           # color Bootstrap de la insignia
    ident: int           # id del registro de origen (desempata el orden)
    inspeccion_id: int | None = None  # para enlazar al detalle de la inspección


class TrazabilidadService:
    """Reconstruye la historia de un lote: sus eventos, inspecciones y alertas (RF-15, RF-18)."""

    @staticmethod
    def lotes_para_elegir():
        return Lote.objects.order_by("-fecha_inicio", "-id")

    @staticmethod
    def resumen(lote):
        """Cifras de cabecera: inspecciones por estado, alertas y eventos del lote."""
        consulta = Inspeccion.objects.filter(batch__lote=lote)
        resumen = IndicadorService.conteos(consulta)
        periodo = consulta.order_by().aggregate(primera=Min("capturada_en"), ultima=Max("capturada_en"))
        alertas = Alerta.objects.filter(inspeccion__batch__lote=lote).order_by().aggregate(
            criticas=Count("id", filter=Q(severidad__nombre=SeveridadAlerta.CRITICA)),
            advertencias=Count("id", filter=Q(severidad__nombre=SeveridadAlerta.ADVERTENCIA)),
            pendientes=Count("id", filter=Q(visualizada_en__isnull=True)),
        )
        return {
            **resumen,
            **periodo,
            **alertas,
            "eventos": EventoLote.objects.filter(lote=lote).count(),
        }

    @staticmethod
    def linea_de_tiempo(lote, mostrar=MOSTRAR_TODO):
        """Entradas del lote en orden cronológico (de la más antigua a la más nueva).

        Una alerta se ubica en el momento de la inspección que la originó (capturada_en) y no en su
        fecha de emisión: la alerta es inmutable (RN-07) y su emisión puede ser posterior al hecho
        (datos de demostración cargados después, reintentos). Así siempre queda justo tras su inspección.
        """
        entradas = []
        if mostrar in (MOSTRAR_TODO, "eventos"):
            entradas += TrazabilidadService._eventos(lote)
        if mostrar in (MOSTRAR_TODO, "inspecciones"):
            entradas += TrazabilidadService._inspecciones(lote)
        if mostrar in (MOSTRAR_TODO, "alertas"):
            entradas += TrazabilidadService._alertas(lote)
        entradas.sort(key=lambda e: (e.momento, _ORDEN[e.tipo], e.ident))
        return entradas

    @staticmethod
    def _eventos(lote):
        eventos = EventoLote.objects.filter(lote=lote).select_related("tipo", "usuario")
        return [
            Entrada(
                momento=evento.ocurrido_en,
                tipo="evento",
                titulo=evento.tipo.nombre,
                detalle=" · ".join(
                    parte for parte in (evento.detalle, evento.usuario.nombre_completo if evento.usuario else "")
                    if parte
                ) or "—",
                clase="primary",
                ident=evento.pk,
            )
            for evento in eventos
        ]

    @staticmethod
    def _inspecciones(lote):
        inspecciones = Inspeccion.objects.filter(batch__lote=lote)  # el manager ya trae estado, receta y batch
        entradas = []
        for i in inspecciones:
            partes = [f"Batch {i.batch.codigo_externo}", formato_grados(i.angulo_grados), i.estado.nombre]
            if i.limite_min_aplicado is not None:
                partes.append(
                    f"límites {formato_grados(i.limite_min_aplicado)} – {formato_grados(i.limite_max_aplicado)}"
                )
            entradas.append(Entrada(
                momento=i.capturada_en,
                tipo="inspeccion",
                titulo=f"Inspección {i.id_externo}",
                detalle=" · ".join(partes),
                clase=_CLASE_ESTADO.get(i.estado.nombre, "secondary"),
                ident=i.pk,
                inspeccion_id=i.pk,
            ))
        return entradas

    @staticmethod
    def _alertas(lote):
        alertas = Alerta.objects.filter(inspeccion__batch__lote=lote).select_related(
            "severidad", "inspeccion", "visualizada_por"
        )
        entradas = []
        for alerta in alertas:
            detalle = alerta.mensaje
            if alerta.visualizada_en is not None:
                detalle += f" · Vista por {alerta.visualizada_por.nombre_completo}"
            else:
                detalle += " · Pendiente de visualizar"
            entradas.append(Entrada(
                momento=alerta.inspeccion.capturada_en,
                tipo="alerta",
                titulo=f"Alerta {alerta.severidad.nombre.lower()}",
                detalle=detalle,
                clase="danger" if alerta.critica else "warning",
                ident=alerta.pk,
                inspeccion_id=alerta.inspeccion_id,
            ))
        return entradas
