"""Generador de resultados de inspección sintéticos (módulo 7, RNF-12 · CP-36 · K-7).

Produce lo mismo que enviaría la cámara: un diccionario con los campos del contrato
docs/api_ingesta.md, listo para convertir a JSON.

SUPUESTO ACADÉMICO (ES1): ≈1 batch por minuto y una inspección por batch. Los ángulos
siguen una mezcla configurable: la mayoría aprobados cerca del centro del rango, algunos
cerca de un límite (para que el sistema genere alertas de advertencia) y algunos fuera
(rechazos). Los datos son sintéticos, no de Aceros AZA.

No usa Django ni la red: son funciones puras con un generador aleatorio propio, así que
con la misma semilla se obtiene siempre la misma secuencia (pruebas reproducibles).
"""

import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

DOS_DECIMALES = Decimal("0.01")
ANGULO_MAXIMO = Decimal("359.99")  # la API acepta [0, 360)

# Tipos de resultado que se buscan al generar un ángulo.
APROBADO = "aprobado"   # lejos de los límites
CERCANO = "cercano"     # dentro del rango, pero a menos de `margen_cercano` de un límite
RECHAZADO = "rechazado" # fuera del rango

# Estado que informa la cámara en estadoOrigen (solo referencia: el oficial lo calcula el sistema).
ORIGEN_OK = "OK"
ORIGEN_NOK = "NOK"


def redondear(valor):
    """Decimal con 2 decimales, como la columna angulo_grados (NUMERIC(6,2))."""
    return Decimal(str(valor)).quantize(DOS_DECIMALES, rounding=ROUND_HALF_UP)


@dataclass
class ConfiguracionGenerador:
    """Parámetros de la simulación. Los límites son los de la receta del lote."""

    codigo_lote: str
    limite_min: Decimal
    limite_max: Decimal
    inicio: datetime                                # momento del primer batch (con zona horaria)
    intervalo: timedelta = timedelta(minutes=1)     # ≈1 batch por minuto (supuesto ES1)
    proporcion_rechazo: float = 0.08
    proporcion_cercano: float = 0.12
    margen_cercano: Decimal = Decimal("2.00")       # igual al umbral de alerta inicial de Miguel
    rechazo_maximo: Decimal = Decimal("8.00")       # qué tan lejos del rango puede caer un rechazo
    primer_batch: int = 1
    # Prefijo del código de batch. Otra fuente de datos (p. ej. generar_datos_demo) usa uno distinto:
    # si dos fuentes generan el mismo código en el mismo lote, la API responde 409 y la medición se pierde.
    prefijo_batch: str = "B-"
    # Robotic Systems (9-12-2026): enviar también una foto sintética de la captura (visualización dual).
    con_imagen: bool = False

    def __post_init__(self):
        self.limite_min = redondear(self.limite_min)
        self.limite_max = redondear(self.limite_max)
        self.margen_cercano = redondear(self.margen_cercano)
        self.rechazo_maximo = redondear(self.rechazo_maximo)
        if self.inicio.tzinfo is None:
            raise ValueError("inicio debe tener zona horaria (la API la necesita para timestampCaptura).")
        if not (Decimal(0) <= self.limite_min < self.limite_max <= ANGULO_MAXIMO):
            raise ValueError("Los límites deben cumplir 0 <= mínimo < máximo < 360.")
        if self.proporcion_rechazo < 0 or self.proporcion_cercano < 0 \
                or self.proporcion_rechazo + self.proporcion_cercano > 1:
            raise ValueError("Las proporciones deben ser >= 0 y sumar como máximo 1.")
        if not self.prefijo_batch.strip() or len(self.prefijo_batch) > 30:
            raise ValueError("El prefijo de batch no puede estar vacío ni superar 30 caracteres.")
        if self.intervalo <= timedelta(0):
            raise ValueError("El intervalo entre batches debe ser positivo.")
        # Un «aprobado» debe quedar a más de `margen` de ambos límites: el rango necesita espacio para eso.
        if self.margen_cercano * 2 + DOS_DECIMALES * 2 >= self.limite_max - self.limite_min:
            raise ValueError("El rango de la receta es demasiado angosto para el margen de «cercano».")
        if self.margen_cercano < 0 or self.rechazo_maximo < DOS_DECIMALES:
            raise ValueError("El margen no puede ser negativo y el rechazo máximo debe ser al menos 0,01.")


@dataclass
class Generador:
    """Genera resultados uno tras otro: cada llamada a siguiente() es un batch nuevo."""

    config: ConfiguracionGenerador
    semilla: int | None = None
    _azar: random.Random = field(init=False, repr=False)
    _numero: int = field(init=False)

    def __post_init__(self):
        # bandit B311: random no sirve para seguridad. Aquí solo sortea ángulos de prueba.
        # Es un Random propio: no altera el random global.
        self._azar = random.Random(self.semilla)  # nosec B311
        self._numero = self.config.primer_batch

    # ---------- elección del ángulo ----------

    def elegir_tipo(self):
        """Sortea si el próximo resultado será aprobado, cercano o rechazado."""
        sorteo = self._azar.random()
        if sorteo < self.config.proporcion_rechazo:
            return RECHAZADO
        if sorteo < self.config.proporcion_rechazo + self.config.proporcion_cercano:
            return CERCANO
        return APROBADO

    def angulo(self, tipo):
        """Un ángulo con 2 decimales del tipo pedido, siempre dentro de [0, 360)."""
        c = self.config
        if tipo == APROBADO:
            # Lejos de ambos límites: entre (mínimo + margen) y (máximo − margen), sin tocar los bordes.
            desde, hasta = c.limite_min + c.margen_cercano, c.limite_max - c.margen_cercano
            valor = redondear(self._azar.uniform(float(desde), float(hasta)))
            return min(max(valor, desde + DOS_DECIMALES), hasta - DOS_DECIMALES)
        if tipo == CERCANO:
            # Dentro del rango, a lo más `margen` de uno de los límites (los bordes cuentan: D-05).
            distancia = redondear(self._azar.uniform(0, float(c.margen_cercano)))
            valor = c.limite_min + distancia if self._azar.random() < 0.5 else c.limite_max - distancia
            return valor
        if tipo == RECHAZADO:
            # Fuera del rango, entre 0,01 y `rechazo_maximo` grados; sin salir de [0, 360).
            exceso = max(redondear(self._azar.uniform(0.01, float(c.rechazo_maximo))), DOS_DECIMALES)
            por_debajo = c.limite_min - exceso
            por_encima = c.limite_max + exceso
            opciones = [v for v in (por_debajo, por_encima) if Decimal(0) <= v <= ANGULO_MAXIMO]
            if not opciones:  # receta de 0 a 359,99: no existe un rechazo posible
                raise ValueError("Con estos límites no hay ángulos válidos fuera del rango.")
            return self._azar.choice(opciones)
        raise ValueError(f"Tipo de resultado desconocido: {tipo}")

    # ---------- resultado completo ----------

    @property
    def numero_actual(self):
        """Número del último batch entregado por siguiente() (para guardarlo en la cola)."""
        return self._numero - 1

    def siguiente(self, capturada_en=None):
        """Devuelve el próximo resultado como diccionario del contrato K-7.

        Por defecto la hora de captura es sintética (inicio + un intervalo por batch). El
        programa en tiempo real pasa `capturada_en` con la hora del reloj al generar.
        """
        c = self.config
        numero = self._numero
        self._numero += 1
        if capturada_en is not None and capturada_en.tzinfo is None:
            raise ValueError("capturada_en debe tener zona horaria.")

        angulo = self.angulo(self.elegir_tipo())
        dentro = c.limite_min <= angulo <= c.limite_max
        codigo_batch = f"{c.prefijo_batch}{numero:06d}"  # máx. 30 + 6 = 36 caracteres (columna: 40)
        resultado = {
            "idExterno": f"{codigo_batch}-1",  # una inspección por batch (supuesto ES1)
            "codigoLote": c.codigo_lote,
            "codigoBatch": codigo_batch,
            "anguloGrados": float(angulo),     # número JSON; con 2 decimales se representa exacto al leerlo
            "timestampCaptura": (capturada_en or c.inicio + (numero - c.primer_batch) * c.intervalo).isoformat(),
            "estadoOrigen": ORIGEN_OK if dentro else ORIGEN_NOK,
        }
        if c.con_imagen:
            from .imagen import en_base64  # Pillow solo hace falta si se piden fotos

            resultado["imagenBase64"] = en_base64(angulo, c.limite_min, c.limite_max, codigo_batch)
        return resultado

    def generar(self, cantidad):
        """Lista con los próximos `cantidad` resultados."""
        return [self.siguiente() for _ in range(cantidad)]
