"""Modelos del módulo de producción.

Tablas (DER físico): turno, estado_lote, lote, batch, tipo_evento_lote y evento_lote.
SC-01 agrega: motivo_cierre_turno y asignacion_turno (operador a cargo de un lote en el tiempo).
Cubre: RF-10 · RF-15 · RN-03 · RN-05 · RN-06 · CU-14 y CU-16 (base de datos) · CP-19 · SC-01 (RF-21, RN-09).

Un lote agrupa la producción bajo una receta obligatoria. Cada batch es un disparo
de la cámara dentro de un lote, y cada evento de lote queda en su bitácora (RF-15).
"""

from django.conf import settings
from django.contrib.postgres.constraints import ExclusionConstraint
from django.contrib.postgres.fields import DateTimeRangeField, RangeBoundary, RangeOperators
from django.db import models
from django.db.models import F, Func, Q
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
    # Operador asignado al abrir el lote (RF-15). Opcional. Desde SC-01, quién estuvo a cargo en cada
    # momento lo dice AsignacionTurno (relevos incluidos); este campo es el operador inicial.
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
    # Robotic Systems: «código que habla», con lote (y su receta y fecha), número de batch, día y hora.
    numero = models.PositiveIntegerField("n.º de batch en el lote")
    codigo = models.CharField("código AZA", max_length=60, unique=True)

    class Meta:
        db_table = "batch"
        verbose_name_plural = "batches"
        ordering = ["timestamp_gatillo", "id"]
        constraints = [
            # RN-05 (parte del lote): el mismo código no se repite dentro de un lote.
            models.UniqueConstraint(fields=["lote", "codigo_externo"], name="uq_batch_lote_codigo"),
            models.UniqueConstraint(fields=["lote", "numero"], name="uq_batch_lote_numero"),
        ]

    def __str__(self):
        return f"{self.lote.codigo} · {self.codigo_externo}"

    def save(self, *args, **kwargs):
        self.codigo_externo = self.codigo_externo.strip()  # se respeta tal como lo envía la cámara
        if not self.numero:  # el siguiente del lote (la ingesta bloquea el lote para que no se repita)
            ultimo = Batch.objects.filter(lote_id=self.lote_id).aggregate(models.Max("numero"))["numero__max"]
            self.numero = (ultimo or 0) + 1
        if not self.codigo:
            from .codigos import codigo_de_batch

            self.codigo = codigo_de_batch(self.lote.codigo, self.numero, self.timestamp_gatillo)
        super().save(*args, **kwargs)


class TipoEventoLote(models.Model):
    """Catálogo de tipos de evento de un lote: Apertura, Cierre y Observación (tabla propia)."""

    APERTURA = "Apertura"
    CIERRE = "Cierre"
    OBSERVACION = "Observación"
    INICIO_TURNO = "Inicio de turno"   # SC-01: un operador toma el lote
    FIN_TURNO = "Fin de turno"         # SC-01: el operador entrega, es relevado o se cierra el lote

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


# ---------------------------------------------------------------------------
# Turnos de operador (SC-01): quién estuvo a cargo de cada lote y en qué horario.
# ---------------------------------------------------------------------------

class MotivoCierreTurno(models.Model):
    """Catálogo de motivos por los que termina un turno de operador (tabla propia)."""

    ENTREGA = "Entrega"                       # el operador entrega su turno
    RELEVO = "Relevo"                         # otro operador toma el lote
    CIERRE_LOTE = "Cierre de lote"            # el lote se cerró
    CIERRE_SUPERVISOR = "Cierre por supervisor"  # turno olvidado, cerrado por Supervisor o Administrador
    RETROACTIVO = "Registro retroactivo"      # turno pasado que registró un Supervisor (ya nace cerrado)

    id = models.SmallAutoField(primary_key=True)
    nombre = models.CharField(max_length=30, unique=True)

    class Meta:
        db_table = "motivo_cierre_turno"
        verbose_name = "motivo de cierre de turno"
        verbose_name_plural = "motivos de cierre de turno"
        ordering = ["id"]

    def __str__(self):
        return self.nombre


class TsTzRange(Func):
    """(inicio, fin) como rango de PostgreSQL. fin vacío = rango abierto hacia el futuro. Borde [inicio, fin)."""

    function = "TSTZRANGE"
    output_field = DateTimeRangeField()


class AsignacionTurnoManager(models.Manager):
    def get_queryset(self):
        return super().get_queryset().select_related("lote", "operador", "motivo_cierre")


class AsignacionTurno(models.Model):
    """Un operador a cargo de un lote entre `inicio` y `fin` (SC-01: RF-21, RN-09, RN-10).

    - `fin` vacío = el turno sigue en curso.
    - Un lote nunca tiene dos turnos que se crucen en el tiempo: lo impide la propia base de datos
      (restricción EXCLUDE), aunque alguien escriba directo en PostgreSQL. El borde es [inicio, fin):
      en el instante exacto de un relevo, el responsable es quien entra.
    - Cada inspección guarda el turno vigente al capturarse (copia, igual que RN-02): cerrar o
      corregir un turno después no cambia a quién se atribuyó lo ya registrado.
    """

    id = models.BigAutoField(primary_key=True)
    lote = models.ForeignKey(Lote, on_delete=models.PROTECT, related_name="asignaciones")
    operador = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="asignaciones_turno",
    )
    inicio = models.DateTimeField()
    fin = models.DateTimeField(null=True, blank=True)
    # Quién registró el inicio: el propio operador, o un Supervisor/Administrador que lo asignó.
    abierta_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    cerrada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+",
    )
    motivo_cierre = models.ForeignKey(
        MotivoCierreTurno, on_delete=models.PROTECT, null=True, blank=True, related_name="asignaciones",
    )
    regularizada = models.BooleanField("registrada después", default=False)

    objects = AsignacionTurnoManager()

    class Meta:
        db_table = "asignacion_turno"
        verbose_name = "turno de operador"
        verbose_name_plural = "turnos de operador"
        ordering = ["-inicio", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(fin__isnull=True) | Q(fin__gt=F("inicio")),
                name="ck_asignacion_fin_posterior",
                violation_error_message="El término del turno debe ser posterior a su inicio.",
            ),
            # Un turno cerrado tiene motivo; uno en curso no.
            models.CheckConstraint(
                condition=Q(fin__isnull=True, motivo_cierre__isnull=True)
                | Q(fin__isnull=False, motivo_cierre__isnull=False),
                name="ck_asignacion_motivo_si_cerrada",
                violation_error_message="Un turno cerrado debe indicar el motivo de cierre.",
            ),
            # RN-09: dos turnos del mismo lote no se cruzan (requiere la extensión btree_gist).
            ExclusionConstraint(
                name="ex_asignacion_lote_sin_solape",
                expressions=[
                    (TsTzRange("inicio", "fin", RangeBoundary()), RangeOperators.OVERLAPS),
                    ("lote", RangeOperators.EQUAL),
                ],
                violation_error_message="El lote ya tiene un operador a cargo en ese horario.",
            ),
            # RN-09 (D-15): un operador no está a cargo de dos lotes a la vez.
            ExclusionConstraint(
                name="ex_asignacion_operador_sin_solape",
                expressions=[
                    (TsTzRange("inicio", "fin", RangeBoundary()), RangeOperators.OVERLAPS),
                    ("operador", RangeOperators.EQUAL),
                ],
                violation_error_message="El operador ya está a cargo de otro lote en ese horario.",
            ),
        ]
        indexes = [
            # «Mis turnos» y el filtro por operador de la pantalla de turnos.
            models.Index("operador", F("inicio").desc(), name="idx_asig_operador_inicio"),
        ]

    def __str__(self):
        return f"{self.operador} · {self.lote.codigo} · {self.inicio:%d-%m-%Y %H:%M}"

    @property
    def abierta(self):
        return self.fin is None

    @property
    def turno(self):
        """Turno de planta (Mañana, Tarde, Noche) en que empezó. Se calcula; no se guarda."""
        return Turno.de_la_hora(self.inicio)
