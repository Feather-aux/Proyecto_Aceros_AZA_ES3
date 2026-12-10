"""Reglas de la ingesta de inspecciones (módulo 6 del Plan ES3, Tomás).

Cubre: RF-06 · RF-07 · RF-08 · RN-02 · RN-04 · RN-05 · RN-06 · CU-13 · CP-05, CP-09, CP-11.

Sigue el diagrama de secuencia de la ES2 (Figura 5, CU-13):
    1. Buscar el lote.                          -> LoteInexistente
    2. ¿Ya existe la inspección (batch, id)?     -> InspeccionDuplicada  (RN-05)
    3. Obtener o crear el batch del lote.        -> LoteCerrado          (RN-06, servicio de Gustavo)
    4. Receta habilitada del lote, o ninguna    -> estado Sin receta    (RN-04)
    5. Copiar límites y umbral, calcular estado (RN-02)
    6. Atribuir al operador a cargo del lote en el instante de CAPTURA (SC-01, RF-22, RN-10).
    7. Guardar la inspección y evaluar alertas, todo en UNA transacción.

La API (paso siguiente) traduce cada excepción a su respuesta HTTP: 400, 409, etc.
"""

from dataclasses import dataclass, field

from django.db import IntegrityError, transaction

from alertas.servicios import AlertaService
from produccion.asignaciones import asignacion_vigente
from produccion.models import Lote
from produccion.servicios import LoteCerrado, obtener_o_crear_batch

from .models import CapturaInspeccion, EstadoInspeccion, Inspeccion

__all__ = [
    "ErrorIngesta", "InspeccionDuplicada", "LoteCerrado", "LoteInexistente",
    "ResultadoIngesta", "calcular_estado", "registrar_inspeccion",
]


# ---------- Errores de la ingesta ----------

class ErrorIngesta(Exception):
    """Base de los errores de negocio de la ingesta (la API los convierte en respuestas)."""


class LoteInexistente(ErrorIngesta):
    """El código de lote enviado no existe."""


class InspeccionDuplicada(ErrorIngesta):
    """RN-05: ya existe una inspección con el mismo batch e identificador externo."""

    def __init__(self, existente):
        self.existente = existente
        super().__init__(f"La inspección {existente.id_externo} del batch {existente.batch} ya fue registrada.")


@dataclass
class ResultadoIngesta:
    """Lo que devuelve registrar_inspeccion(): la inspección guardada y las alertas que generó."""

    inspeccion: Inspeccion
    alertas: list = field(default_factory=list)


# ---------- Integración con alertas (Miguel, contrato K-6) ----------
# Dos funciones pequeñas que envuelven AlertaService: la ingesta depende solo de estos
# dos nombres, y las pruebas pueden reemplazarlos para simular una falla de alertas.

def obtener_umbral():
    """Umbral de alerta vigente, en grados (lo lee de parametro_sistema, RF-19)."""
    return AlertaService.obtener_umbral()


def evaluar_alertas(inspeccion):
    """Alertas generadas por la inspección, como lista (vacía si no corresponde ninguna).

    AlertaService.evaluar() devuelve una alerta o None, porque una inspección tiene a lo
    sumo una alerta (Alerta.inspeccion es OneToOne). La lista es el formato de la
    respuesta 201 de la ES2 (Figura 5: {id, estado, alertas[]}).
    """
    alerta = AlertaService.evaluar(inspeccion)
    return [] if alerta is None else [alerta]


# ---------- Reglas ----------

def calcular_estado(angulo, limite_min=None, limite_max=None):
    """Devuelve el nombre del estado de una inspección según los límites de su receta.

    Es una función pura: no consulta la base de datos ni depende de la hora,
    así que se prueba sin servidor ni base de datos.

    - Sin límites (no hay receta habilitada)  -> Sin receta (RN-04).
    - limite_min <= angulo <= limite_max      -> Aprobado (los bordes cuentan como dentro).
    - Fuera de ese rango                       -> Rechazado.

    Los valores deben llegar como Decimal (no float), igual que en la base de datos,
    para que 170.00 sea exactamente 170.00 y no 169.99999.
    """
    if limite_min is None or limite_max is None:
        return EstadoInspeccion.SIN_RECETA
    if limite_min <= angulo <= limite_max:
        return EstadoInspeccion.APROBADO
    return EstadoInspeccion.RECHAZADO


def registrar_inspeccion(*, codigo_lote, codigo_batch, id_externo, angulo_grados, capturada_en,
                         estado_origen="", token=None, captura=None):
    """Registra una inspección recibida del sistema de captura y devuelve un ResultadoIngesta.

    Los datos llegan ya validados en tipo y formato por la API (RF-07): angulo_grados es
    Decimal y capturada_en es una fecha con zona horaria.

    Lanza LoteInexistente, InspeccionDuplicada o LoteCerrado. Si algo falla, no queda
    nada guardado (ni batch, ni inspección, ni alertas): todo va en una transacción.
    """
    codigo_lote = codigo_lote.strip().upper()  # Lote guarda su código en mayúsculas
    codigo_batch = codigo_batch.strip()
    id_externo = id_externo.strip()

    with transaction.atomic():
        lote = Lote.objects.filter(codigo=codigo_lote).first()
        if lote is None:
            raise LoteInexistente(f"No existe el lote {codigo_lote}.")

        # RN-05 antes que RN-06: un reintento de algo ya guardado es un duplicado,
        # aunque el lote se haya cerrado después.
        existente = Inspeccion.objects.filter(
            batch__lote=lote, batch__codigo_externo=codigo_batch, id_externo=id_externo,
        ).first()
        if existente is not None:
            raise InspeccionDuplicada(existente)

        batch = obtener_o_crear_batch(lote, codigo_batch, capturada_en)  # LoteCerrado si está cerrado

        # RN-04: solo una receta habilitada da límites. Sin ella, el estado es Sin receta.
        receta = lote.receta if lote.receta.habilitada else None
        limite_min = receta.limite_min if receta else None
        limite_max = receta.limite_max if receta else None
        estado = EstadoInspeccion.objects.get(nombre=calcular_estado(angulo_grados, limite_min, limite_max))

        # SC-01: quién estaba a cargo del lote cuando la cámara MIDIÓ (no cuando llegó el dato): una
        # inspección que la cola del simulador entrega tarde se atribuye igual al turno correcto.
        asignacion = asignacion_vigente(lote.pk, capturada_en)

        try:
            # Savepoint propio: si choca con el UNIQUE, se deshace solo este INSERT.
            with transaction.atomic():
                inspeccion = Inspeccion.objects.create(
                    batch=batch, id_externo=id_externo, angulo_grados=angulo_grados,
                    estado=estado, estado_origen=estado_origen, receta=receta,
                    limite_min_aplicado=limite_min, limite_max_aplicado=limite_max,  # copia, RN-02
                    umbral_aplicado=obtener_umbral(),                                # copia, RN-02
                    capturada_en=capturada_en, token_ingesta=token,
                    asignacion=asignacion, operador_id=asignacion.operador_id if asignacion else None,  # copia
                )
        except IntegrityError:
            # Dos envíos iguales al mismo tiempo: el otro ganó la carrera. Lo tratamos como duplicado.
            existente = Inspeccion.objects.filter(batch=batch, id_externo=id_externo).first()
            if existente is None:
                raise  # fue otra restricción (p. ej. ángulo fuera de rango): error real
            raise InspeccionDuplicada(existente) from None

        if captura is not None:  # Robotic Systems: foto opcional, ya validada (capturas.decodificar)
            contenido, tipo, ancho, alto = captura
            CapturaInspeccion.objects.create(inspeccion=inspeccion, imagen=contenido, tipo=tipo,
                                             ancho=ancho, alto=alto, peso_bytes=len(contenido))
        alertas = evaluar_alertas(inspeccion)  # misma transacción: si falla, no queda la inspección
        return ResultadoIngesta(inspeccion=inspeccion, alertas=alertas)
