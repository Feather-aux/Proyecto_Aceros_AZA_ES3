"""Modelos del módulo de producción.

Tablas (DER físico): turno, estado_lote, lote, batch, tipo_evento_lote y evento_lote.
Cubre: RF-10 · RF-15 · RN-03 · RN-05 · RN-06 · CU-14 y CU-16 (base de datos) · CP-19.

Un lote agrupa la producción bajo una receta obligatoria. Cada batch es un disparo
de la cámara dentro de un lote, y cada evento de lote queda en su bitácora (RF-15).
"""

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from recetas.models import Receta


class Turno(models.Model):
    """Turnos operativos de la planta (tabla propia).

    SUPUESTO ACADÉMICO: 3 turnos de 8 horas (Mañana 06-14, Tarde 14-22, Noche 22-06),
    los mismos de monitoreo/turnos.py. Se cargan en la migración 0002_datos_iniciales.
    """

    MANANA = "Mañana"
    TARDE = "Tarde"
    NOCHE = "Noche"

    id = models.SmallAutoField(primary_key=True)
    nombre = models.CharField(max_length=10, unique=True)
    hora_inicio = models.TimeField()
    hora_fin = models.TimeField()

    class Meta:
        db_table = "turno"
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(
                condition=~Q(hora_inicio=F("hora_fin")),
                name="ck_turno_horas_distintas",
                violation_error_message="La hora de inicio y la de término deben ser distintas.",
            ),
        ]

    def __str__(self):
        return self.nombre

    def incluye(self, hora):
        """True si la hora (sin fecha) cae en este turno. El inicio cuenta; el término no."""
        if self.hora_inicio < self.hora_fin:
            return self.hora_inicio <= hora < self.hora_fin
        # El turno cruza la medianoche (22:00 a 06:00).
        return hora >= self.hora_inicio or hora < self.hora_fin

    @classmethod
    def de_la_hora(cls, momento):
        """Devuelve el turno al que pertenece una fecha y hora, en la hora local de Santiago."""
        hora = timezone.localtime(momento).time()
        return next(turno for turno in cls.objects.all() if turno.incluye(hora))


class EstadoLote(models.Model):
    """Catálogo de estados de un lote: Abierto y Cerrado (tabla propia)."""

    ABIERTO = "Abierto"
    CERRADO = "Cerrado"

    id = models.SmallAutoField(primary_key=True)
    nombre = models.CharField(max_length=20, unique=True)

    class Meta:
        db_table = "estado_lote"
        verbose_name = "estado de lote"
        verbose_name_plural = "estados de lote"
        ordering = ["id"]

    def __str__(self):
        return self.nombre


class LoteManager(models.Manager):
    def get_queryset(self):
        # Receta, estado y turno en la misma consulta (JOIN): listar lotes no hace consultas extra.
        return super().get_queryset().select_related("receta__estado", "estado", "turno")


class Lote(models.Model):
    """Agrupación de producción bajo una receta (RF-10). La receta es obligatoria (N-08)."""

    id = models.BigAutoField(primary_key=True)
    codigo = models.CharField("código", max_length=30, unique=True)
    # PROTECT: una receta con lotes no se puede borrar; el lote conserva su receta (RN-03).
    receta = models.ForeignKey(Receta, on_delete=models.PROTECT, related_name="lotes")
    turno = models.ForeignKey(Turno, on_delete=models.PROTECT, related_name="lotes")
    fecha_inicio = models.DateTimeField("fecha de inicio", default=timezone.now)
    fecha_cierre = models.DateTimeField("fecha de cierre", null=True, blank=True)
    estado = models.ForeignKey(EstadoLote, on_delete=models.PROTECT, related_name="lotes")
    # Operador a cargo (RF-15). Opcional: quien crea el lote queda en el evento «Apertura».
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
        related_name="lotes_a_cargo", verbose_name="operador a cargo",
    )

    objects = LoteManager()

    class Meta:
        db_table = "lote"
        ordering = ["-fecha_inicio", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(fecha_cierre__isnull=True) | Q(fecha_cierre__gte=F("fecha_inicio")),
                name="ck_lote_fechas",
                violation_error_message="La fecha de cierre no puede ser anterior a la de inicio.",
            ),
        ]

    def __str__(self):
        return self.codigo

    @property
    def abierto(self):
        """RN-06: solo un lote abierto admite inspecciones nuevas."""
        return self.estado.nombre == EstadoLote.ABIERTO

    def save(self, *args, **kwargs):
        self.codigo = self.codigo.strip().upper()
        if self.estado_id is None:  # por defecto, un lote nuevo queda abierto
            self.estado = EstadoLote.objects.get(nombre=EstadoLote.ABIERTO)
        if self.turno_id is None:  # por defecto, el turno de la fecha de inicio
            self.turno = Turno.de_la_hora(self.fecha_inicio)
        super().save(*args, **kwargs)


class Batch(models.Model):
    """Un disparo de la cámara dentro de un lote. Lo crea la ingesta al recibir una inspección."""

    id = models.BigAutoField(primary_key=True)
    lote = models.ForeignKey(Lote, on_delete=models.PROTECT, related_name="batches")
    codigo_externo = models.CharField("código externo", max_length=40)  # el que envía el sistema de captura
    timestamp_gatillo = models.DateTimeField("momento del gatillo")

    class Meta:
        db_table = "batch"
        verbose_name_plural = "batches"
        ordering = ["timestamp_gatillo", "id"]
        constraints = [
            # RN-05 (parte del lote): el mismo código no se repite dentro de un lote.
            models.UniqueConstraint(fields=["lote", "codigo_externo"], name="uq_batch_lote_codigo"),
        ]

    def __str__(self):
        return f"{self.lote.codigo} · {self.codigo_externo}"

    def save(self, *args, **kwargs):
        self.codigo_externo = self.codigo_externo.strip()  # se respeta tal como lo envía la cámara
        super().save(*args, **kwargs)


class TipoEventoLote(models.Model):
    """Catálogo de tipos de evento de un lote: Apertura, Cierre y Observación (tabla propia)."""

    APERTURA = "Apertura"
    CIERRE = "Cierre"
    OBSERVACION = "Observación"

    id = models.SmallAutoField(primary_key=True)
    nombre = models.CharField(max_length=30, unique=True)

    class Meta:
        db_table = "tipo_evento_lote"
        verbose_name = "tipo de evento de lote"
        verbose_name_plural = "tipos de evento de lote"
        ordering = ["id"]

    def __str__(self):
        return self.nombre


class EventoLote(models.Model):
    """Una entrada de la bitácora de un lote (RF-15). Las inspecciones y las alertas tienen su propia tabla."""

    id = models.BigAutoField(primary_key=True)
    lote = models.ForeignKey(Lote, on_delete=models.PROTECT, related_name="eventos")
    tipo = models.ForeignKey(TipoEventoLote, on_delete=models.PROTECT, related_name="eventos")
    detalle = models.CharField(max_length=255, blank=True)
    ocurrido_en = models.DateTimeField(default=timezone.now)
    # Vacío cuando el evento lo genera el sistema y no una persona.
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="eventos_lote",
    )

    class Meta:
        db_table = "evento_lote"
        verbose_name = "evento de lote"
        verbose_name_plural = "eventos de lote"
        ordering = ["ocurrido_en", "id"]
        indexes = [
            # ES2 §5.3: línea de tiempo de un lote (RF-15).
            models.Index(fields=["lote", "ocurrido_en"], name="idx_evlote_lote_fecha"),
        ]

    def __str__(self):
        return f"{self.lote.codigo} · {self.tipo.nombre}"
