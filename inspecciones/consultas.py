"""Consultas de lectura de los módulos 11 y 12: trazabilidad de lote e indicadores.

Cubre: CU-06, CU-07, CU-08 · RF-15, RF-16, RF-17, RF-18 · SC-01 (RF-24, RF-25: indicadores por operador).
Es solo lectura: nada de aquí crea, cambia ni borra datos (las alertas son inmutables, RN-07).

Definición usada en todos los indicadores (SUPUESTO ACADÉMICO por validar con la contraparte):
    tasa de aprobación = aprobadas / (aprobadas + rechazadas)
Las inspecciones «Sin receta» no se pueden juzgar contra límites, así que no entran en la tasa;
se muestran aparte para que no queden ocultas.
"""

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from math import sqrt
from statistics import median

from django.db.models import Avg, Count, Max, Min, Q
from django.db.models.functions import ExtractHour, Trunc
from django.utils import timezone

from aceros_aza.fechas import filtro_por_dias
from alertas.models import Alerta, SeveridadAlerta
from alertas.reglas import formato_grados
from produccion.models import AsignacionTurno, EventoLote, Lote, Turno

from .models import EstadoInspeccion, Inspeccion

SIN_RECETA_TEXTO = "Sin receta asociada"
SIN_OPERADOR_TEXTO = "Sin operador asignado"
LIMITE_LOTES = 20  # el dashboard muestra los últimos lotes del período, no cientos
# SC-01 (RN-11), SUPUESTO ACADÉMICO: con menos resultados evaluados, la tasa de un operador cambia demasiado
# con cada inspección para compararla con otra. Se muestra, pero marcada como «muestra insuficiente».
MUESTRA_MINIMA = 30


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


def _porcentaje(fraccion):
    return (Decimal(str(fraccion)) * 100).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def muestra_suficiente(aprobadas, rechazadas):
    """RN-11: True si hay al menos MUESTRA_MINIMA resultados evaluados (aprobadas + rechazadas)."""
    return aprobadas + rechazadas >= MUESTRA_MINIMA


def intervalo_wilson(aprobadas, rechazadas, z=1.96):
    """Rango probable (95 %) de la tasa de aprobación real, en %, como (mínimo, máximo); None sin datos.

    Intervalo de Wilson: con pocos datos el rango es ancho, y así se ve cuánto puede cambiar la tasa
    por azar. Dos operadores cuyos rangos se superponen mucho no se distinguen con estos datos.
    """
    n = aprobadas + rechazadas
    if n == 0:
        return None
    p = aprobadas / n
    denominador = 1 + z * z / n
    centro = (p + z * z / (2 * n)) / denominador
    margen = z * sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denominador
    return _porcentaje(max(0.0, centro - margen)), _porcentaje(min(1.0, centro + margen))


def tasa_esperada(evaluadas_por_receta, tasa_planta_por_receta):
    """Tasa (en %) que habría logrado la planta con la misma mezcla de recetas que trabajó el operador.

    `evaluadas_por_receta`: {receta_id: aprobadas + rechazadas del operador}.
    `tasa_planta_por_receta`: {receta_id: tasa de toda la planta en esa receta, como fracción 0–1}.
    Así no se castiga a quien recibe las recetas más difíciles: se le compara con lo que la planta
    logra en ESAS recetas. Devuelve None si el operador no tiene resultados evaluados.
    """
    total = sum(evaluadas_por_receta.values())
    if total == 0:
        return None
    suma = sum(n * tasa_planta_por_receta[receta] for receta, n in evaluadas_por_receta.items() if n)
    return _porcentaje(suma / total)


def formato_diferencia(diferencia):
    """Decimal('2.0') -> '+2,0 pts'; Decimal('-1.5') -> '−1,5 pts'; None -> '—'."""
    if diferencia is None:
        return "—"
    signo = "+" if diferencia > 0 else ("−" if diferencia < 0 else "±")
    return f"{signo}{abs(diferencia):.1f}".replace(".", ",") + " pts"


def mediana_minutos(duraciones):
    """Mediana de una lista de timedelta, en minutos con 1 decimal; None si está vacía."""
    if not duraciones:
        return None
    minutos = median(d.total_seconds() / 60 for d in duraciones)
    return Decimal(str(minutos)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


# Evolución en el tiempo (HU06 · observación 12 del docente): el tamaño de cada punto del gráfico
# depende del largo del período, para que la línea tenga suficientes puntos sin volverse ilegible.
MAX_DIAS_POR_HORA = 2     # hasta 2 días: un punto por hora (≤ 48 puntos)
MAX_DIAS_POR_DIA = 92     # hasta ~3 meses: un punto por día (≤ 92 puntos); más largo: uno por semana


def elegir_granularidad(inicio, fin):
    """'hour', 'day' o 'week' según cuántos días hay entre dos instantes (fin incluido)."""
    dias = (fin - inicio).total_seconds() / 86400
    if dias <= MAX_DIAS_POR_HORA:
        return "hour"
    return "day" if dias <= MAX_DIAS_POR_DIA else "week"


def _inicio_de_tramo(instante, granularidad):
    """Primer instante (hora de Santiago) del tramo que contiene `instante`."""
    local = timezone.localtime(instante)
    if granularidad == "hour":
        return local.replace(minute=0, second=0, microsecond=0)
    dia = local.replace(hour=0, minute=0, second=0, microsecond=0)
    return dia if granularidad == "day" else dia - timedelta(days=dia.weekday())  # semana desde el lunes


def _siguiente_tramo(inicio, granularidad):
    if granularidad == "hour":
        return timezone.localtime(inicio + timedelta(hours=1))  # en UTC: correcto también al cambiar la hora
    paso = timedelta(days=1 if granularidad == "day" else 7)
    return timezone.make_aware(datetime.combine(inicio.date() + paso, time.min))


def etiqueta_de_tramo(inicio, granularidad):
    """Texto del eje X: «07-12 14:00», «07-12» o «sem. 07-12»."""
    if granularidad == "hour":
        return f"{inicio:%d-%m %H:00}"
    return f"{inicio:%d-%m}" if granularidad == "day" else f"sem. {inicio:%d-%m}"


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
    def por_operador(desde=None, hasta=None, operadores=None):
        """Una fila por operador con inspecciones atribuidas en el período (RF-24), por nombre.

        Además de los conteos y la tasa, cada fila trae:
        - rango: intervalo de Wilson de la tasa (cuánto puede variar por azar).
        - esperada: tasa de la planta con la misma mezcla de recetas del operador; diferencia = tasa − esperada.
        - suficiente: RN-11, al menos MUESTRA_MINIMA resultados evaluados.
        - alertas: alertas de sus inspecciones; respuesta_min: mediana de minutos hasta que se visualizaron.
        `operadores` (opcional) limita a esos usuarios y conserva su orden, con ceros si no tuvieron datos.
        Al final va «Sin operador asignado» si hubo inspecciones sin operador (solo conteos: no se compara).
        """
        periodo = IndicadorService.inspecciones(desde, hasta)
        planta = {
            dato["receta_id"]: dato
            for dato in periodo.filter(receta__isnull=False).values("receta_id").annotate(**_agregados())
        }
        tasa_planta = {
            receta: dato["aprobadas"] / (dato["aprobadas"] + dato["rechazadas"])
            for receta, dato in planta.items() if dato["aprobadas"] + dato["rechazadas"]
        }
        consulta = periodo if operadores is None else periodo.filter(operador__in=operadores)
        datos = consulta.values("operador_id", "operador__nombre_completo", "receta_id").annotate(**_agregados())

        acumulado = {}
        for dato in datos:
            fila = acumulado.setdefault(dato["operador_id"], {
                "operador_id": dato["operador_id"],
                "nombre": dato["operador__nombre_completo"] or SIN_OPERADOR_TEXTO,
                "total": 0, "aprobadas": 0, "rechazadas": 0, "sin_receta": 0,
                "suma_angulos": Decimal("0"), "angulo_minimo": None, "angulo_maximo": None,
                "evaluadas_por_receta": {},
            })
            for clave in ("total", "aprobadas", "rechazadas", "sin_receta"):
                fila[clave] += dato[clave]
            fila["suma_angulos"] += Decimal(str(dato["angulo_promedio"])) * dato["total"]
            for clave, funcion in (("angulo_minimo", min), ("angulo_maximo", max)):
                fila[clave] = dato[clave] if fila[clave] is None else funcion(fila[clave], dato[clave])
            if dato["receta_id"] is not None:
                fila["evaluadas_por_receta"][dato["receta_id"]] = dato["aprobadas"] + dato["rechazadas"]

        respuestas, alertas = IndicadorService._alertas_por_operador(consulta)

        def completar(fila):
            fila["angulo_promedio"] = fila.pop("suma_angulos") / fila["total"] if fila["total"] else None
            evaluadas_por_receta = fila.pop("evaluadas_por_receta", {})
            _completar(fila)
            fila["suficiente"] = muestra_suficiente(fila["aprobadas"], fila["rechazadas"])
            fila["rango"] = intervalo_wilson(fila["aprobadas"], fila["rechazadas"])
            fila["rango_texto"] = "—" if fila["rango"] is None else \
                f"{formato_tasa(fila['rango'][0])} – {formato_tasa(fila['rango'][1])}"
            fila["esperada"] = tasa_esperada(evaluadas_por_receta, tasa_planta)
            fila["esperada_texto"] = formato_tasa(fila["esperada"])
            fila["diferencia"] = (
                None if fila["tasa"] is None or fila["esperada"] is None else fila["tasa"] - fila["esperada"]
            )
            fila["diferencia_texto"] = formato_diferencia(fila["diferencia"])
            fila["alertas"] = alertas.get(fila["operador_id"], 0)
            fila["respuesta_min"] = mediana_minutos(respuestas.get(fila["operador_id"], []))
            return fila

        sin_operador = acumulado.pop(None, None)
        if operadores is None:
            filas = sorted((completar(f) for f in acumulado.values()), key=lambda f: f["nombre"].lower())
            if sin_operador is not None:
                filas.append(completar(sin_operador))
            return filas
        filas = []
        for operador in operadores:
            fila = acumulado.get(operador.pk) or {
                "operador_id": operador.pk, "nombre": operador.nombre_completo, "total": 0, "aprobadas": 0,
                "rechazadas": 0, "sin_receta": 0, "suma_angulos": Decimal("0"), "angulo_minimo": None,
                "angulo_maximo": None, "evaluadas_por_receta": {},
            }
            filas.append(completar(fila))
        return filas

    @staticmethod
    def _alertas_por_operador(inspecciones):
        """({operador_id: [tiempos de respuesta]}, {operador_id: cantidad de alertas}) de esas inspecciones."""
        respuestas, cantidad = {}, {}
        filas = Alerta.objects.filter(inspeccion__in=inspecciones.values("pk")).values_list(
            "inspeccion__operador_id", "emitida_en", "visualizada_en",
        )
        for operador_id, emitida, visualizada in filas:
            cantidad[operador_id] = cantidad.get(operador_id, 0) + 1
            if visualizada is not None and visualizada >= emitida:
                respuestas.setdefault(operador_id, []).append(visualizada - emitida)
        return respuestas, cantidad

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

    @staticmethod
    def evolucion(desde=None, hasta=None, recetas=None):
        """Ángulo medio y tasa de aprobación en el tiempo (HU06 · observación 12).

        Sin `recetas`: una sola serie, «Planta», con todas las inspecciones del período.
        Con `recetas`: una serie por receta, en el orden recibido, para superponer sus curvas.
        Los tramos sin inspecciones quedan en None (la línea se corta: no se inventan datos).
        Devuelve None si el período no tiene inspecciones.
        """
        consulta = IndicadorService.inspecciones(desde, hasta)
        if recetas is not None:
            recetas = list(recetas)
            consulta = consulta.filter(receta__in=recetas)
        extremos = consulta.aggregate(primera=Min("capturada_en"), ultima=Max("capturada_en"))
        if extremos["primera"] is None:
            return None
        # El eje cubre el período pedido; si una fecha falta, la primera o la última inspección.
        inicio = timezone.make_aware(datetime.combine(desde, time.min)) if desde else extremos["primera"]
        fin = timezone.make_aware(datetime.combine(hasta, time.max)) if hasta else extremos["ultima"]
        granularidad = elegir_granularidad(inicio, fin)

        tramos = []
        tramo = _inicio_de_tramo(inicio, granularidad)
        while tramo <= fin:
            tramos.append(tramo)
            tramo = _siguiente_tramo(tramo, granularidad)
        posicion = {etiqueta_de_tramo(t, granularidad): i for i, t in enumerate(tramos)}

        campos = ["tramo"] if recetas is None else ["tramo", "receta_id"]
        datos = (
            consulta.annotate(tramo=Trunc("capturada_en", granularidad, tzinfo=timezone.get_current_timezone()))
            .values(*campos).annotate(**_agregados()).order_by()
        )
        nombres = {None: "Planta"} if recetas is None else {r.pk: r.codigo for r in recetas}
        series = {clave: {"nombre": nombre, "angulos": [None] * len(tramos), "tasas": [None] * len(tramos),
                          "inspecciones": [0] * len(tramos)} for clave, nombre in nombres.items()}
        for dato in datos:
            i = posicion.get(etiqueta_de_tramo(timezone.localtime(dato["tramo"]), granularidad))
            if i is None:
                continue
            fila = _completar(dato)
            serie = series[dato.get("receta_id")]
            serie["inspecciones"][i] = fila["total"]
            serie["angulos"][i] = None if fila["angulo_promedio"] is None else float(fila["angulo_promedio"])
            serie["tasas"][i] = None if fila["tasa"] is None else float(fila["tasa"])
        return {
            "granularidad": {"hour": "hora", "day": "día", "week": "semana"}[granularidad],
            "etiquetas": list(posicion),
            "series": list(series.values()),
        }


# ---------------------------------------------------------------------------
# Indicadores propios del Operador (HU16 · observación 11 del docente)
# ---------------------------------------------------------------------------

def horas_a_cargo(tramos, inicio, fin):
    """Horas a cargo dentro de [inicio, fin), con 1 decimal. `tramos`: pares (desde, hasta o None si sigue)."""
    total = timedelta()
    for desde, hasta in tramos:
        tramo = min(hasta or fin, fin) - max(desde, inicio)
        if tramo > timedelta():
            total += tramo
    return Decimal(str(total.total_seconds() / 3600)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def _porcentaje_de(parte, total):
    return None if not total else (Decimal(parte) * 100 / total).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


class IndicadoresDelOperador:
    """HU16: «necesito ver mis propios indicadores del turno y del mes». Solo lo atribuido al operador.

    Usa las mismas definiciones que la comparación de operadores (RF-24): tasa, rango probable,
    tasa esperada según sus recetas, alertas y mediana de respuesta; agrega % de advertencias y horas.
    """

    @staticmethod
    def _advertencias(inspecciones):
        return Alerta.objects.filter(inspeccion__in=inspecciones.values("pk"),
                                     severidad__nombre=SeveridadAlerta.ADVERTENCIA).count()

    @staticmethod
    def del_turno(turno, ahora=None):
        """Cifras del turno en curso: desde que lo tomó hasta ahora."""
        ahora = ahora or timezone.now()
        inspecciones = Inspeccion.objects.filter(asignacion=turno)
        fila = IndicadorService.conteos(inspecciones)
        respuestas, alertas = IndicadorService._alertas_por_operador(inspecciones)
        fila["alertas"] = alertas.get(turno.operador_id, 0)
        fila["respuesta_min"] = mediana_minutos(respuestas.get(turno.operador_id, []))
        fila["advertencias"] = IndicadoresDelOperador._advertencias(inspecciones)
        fila["pct_advertencias"] = _porcentaje_de(fila["advertencias"], fila["total"])
        fila["horas"] = horas_a_cargo([(turno.inicio, turno.fin)], turno.inicio, ahora)
        fila["lote"] = turno.lote.codigo
        fila["inicio"] = turno.inicio
        return fila

    @staticmethod
    def del_periodo(usuario, desde, hasta, ahora=None):
        """Cifras de `usuario` entre dos días (ambos inclusive), p. ej. un mes."""
        ahora = ahora or timezone.now()
        fila = IndicadorService.por_operador(desde, hasta, operadores=[usuario])[0]
        inspecciones = IndicadorService.inspecciones(desde, hasta).filter(operador=usuario)
        fila["advertencias"] = IndicadoresDelOperador._advertencias(inspecciones)
        fila["pct_advertencias"] = _porcentaje_de(fila["advertencias"], fila["total"])
        inicio = timezone.make_aware(datetime.combine(desde, time.min))
        fin = min(timezone.make_aware(datetime.combine(hasta + timedelta(days=1), time.min)), ahora)
        tramos = AsignacionTurno.objects.filter(operador=usuario, inicio__lt=fin).values_list("inicio", "fin")
        fila["horas"] = horas_a_cargo(list(tramos), inicio, fin)
        return fila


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
            partes = [f"Batch {i.batch.codigo_externo}", formato_grados(i.angulo_grados), i.estado.nombre,
                      f"a cargo de {i.operador.nombre_completo}" if i.operador_id else "sin operador asignado"]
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
