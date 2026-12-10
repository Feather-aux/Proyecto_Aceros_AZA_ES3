"""Modelos del módulo inspecciones (módulo 6 del Plan ES3, Tomás).

Tablas: estado_inspeccion, estado_token_ingesta, token_ingesta e inspeccion.
Cubre: RF-06 · RF-07 · RF-08 · RN-02 · RN-04 · RN-05 · RN-06 · CU-13 · SC-01 (RF-22) · D-08 del Plan ES3
(contrato K-8: modelo de inspección con copia de límites y umbral y clave foránea al token).
"""

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from produccion.models import AsignacionTurno, Batch
from recetas.models import Receta


class EstadoInspeccion(models.Model):
    """Catálogo de estados de una inspección: Aprobado, Rechazado y Sin receta.

    Sigue el mismo patrón que Rol y EstadoUsuario: los estados son registros de
    una tabla (cargados por la migración 0002_datos_iniciales) y las constantes
    evitan escribir el texto "a mano" en el resto del código.
    """

    APROBADO = "Aprobado"
    RECHAZADO = "Rechazado"
    SIN_RECETA = "Sin receta"  # RN-04: el estado nunca queda vacío

    id = models.SmallAutoField(primary_key=True)
    nombre = models.CharField(max_length=20, unique=True)

    class Meta:
        db_table = "estado_inspeccion"
        verbose_name = "estado de inspección"
        verbose_name_plural = "estados de inspección"
        ordering = ["id"]

    def __str__(self):
        return self.nombre


class EstadoTokenIngesta(models.Model):
    """Catálogo de estados de un token de ingesta: Activo y Revocado (D-08).

    Mismo patrón que EstadoInspeccion: registros fijos cargados por migración
    y constantes para no escribir el texto "a mano".
    """

    ACTIVO = "Activo"
    REVOCADO = "Revocado"

    id = models.SmallAutoField(primary_key=True)
    nombre = models.CharField(max_length=20, unique=True)

    class Meta:
        db_table = "estado_token_ingesta"
        verbose_name = "estado de token de ingesta"
        verbose_name_plural = "estados de token de ingesta"
        ordering = ["id"]

    def __str__(self):
        return self.nombre


class TokenIngestaManager(models.Manager):
    def get_queryset(self):
        # Trae el estado en la misma consulta (JOIN): token.activo no hace una consulta extra.
        return super().get_queryset().select_related("estado")


class TokenIngesta(models.Model):
    """Credencial con la que el sistema de captura envía inspecciones a la API (RF-06).

    - Se guarda el HASH (SHA-256) del token, nunca el token: si alguien lee la base
      de datos, no puede enviar inspecciones falsas (STRIDE, suplantación).
    - Nunca se borra, solo se revoca (D-08): cada inspección guardará qué token la
      envió, y si un token se filtra se pueden identificar sus inspecciones.
    """

    id = models.BigAutoField(primary_key=True)
    nombre_cliente = models.CharField("nombre del cliente", max_length=60)
    hash_token = models.CharField(max_length=64, unique=True)  # SHA-256 en hexadecimal (64 caracteres)
    # PROTECT: la base de datos impide borrar un estado que esté en uso.
    estado = models.ForeignKey(EstadoTokenIngesta, on_delete=models.PROTECT, related_name="tokens")
    creado_en = models.DateTimeField("creado en", default=timezone.now)
    revocado_en = models.DateTimeField("revocado en", null=True, blank=True)  # vacío = nunca revocado

    objects = TokenIngestaManager()

    class Meta:
        db_table = "token_ingesta"
        verbose_name = "token de ingesta"
        verbose_name_plural = "tokens de ingesta"
        ordering = ["-creado_en", "-id"]

    def __str__(self):
        return f"{self.nombre_cliente} ({self.estado.nombre})"

    @property
    def activo(self):
        """Solo un token activo puede enviar inspecciones."""
        return self.estado.nombre == EstadoTokenIngesta.ACTIVO

    def save(self, *args, **kwargs):
        self.nombre_cliente = " ".join(self.nombre_cliente.split())  # sin espacios sobrantes
        if self.estado_id is None:  # por defecto, un token nuevo queda activo
            self.estado = EstadoTokenIngesta.objects.get(nombre=EstadoTokenIngesta.ACTIVO)
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        """D-08: un token nunca se borra; se revoca con servicios_tokens.revocar_token()."""
        raise PermissionError("Un token de ingesta no se borra: se revoca.")


class InspeccionManager(models.Manager):
    def get_queryset(self):
        # Estado, receta, batch y lote en la misma consulta (JOIN): listar inspecciones
        # en el historial o el dashboard no hace una consulta extra por fila.
        return super().get_queryset().select_related("estado", "receta", "batch__lote", "operador")


class Inspeccion(models.Model):
    """Resultado de una medición angular enviado por el sistema de captura (RF-06, CU-13).

    Guarda una COPIA de los límites de la receta y del umbral de alerta vigentes al
    momento de la captura (RN-02): si después se edita la receta, esta inspección
    conserva los valores con que se evaluó (CP-18).
    """

    id = models.BigAutoField(primary_key=True)
    # PROTECT: un batch (y por lo tanto su lote) con inspecciones no se puede borrar (RN-06, CP-19).
    # db_index=False: el UNIQUE (batch, id_externo) ya empieza por batch y sirve como índice.
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="inspecciones", db_index=False)
    # Identificador que envía el sistema de captura; no se repite dentro del batch (RN-05).
    id_externo = models.CharField("identificador externo", max_length=60)
    # Decimal, no float: 170.00 se compara exacto contra los límites (igual que en Receta).
    angulo_grados = models.DecimalField("ángulo (°)", max_digits=6, decimal_places=2)
    # db_index=False: idx_insp_estado_fecha ya empieza por estado.
    estado = models.ForeignKey(EstadoInspeccion, on_delete=models.PROTECT, related_name="inspecciones",
                               db_index=False)
    # Estado que informó el equipo de visión (RF-06). Solo referencia: el estado oficial lo calcula el sistema.
    estado_origen = models.CharField("estado informado por la cámara", max_length=12, blank=True)
    # Vacía cuando no hay receta habilitada: el estado queda «Sin receta» (RN-04).
    receta = models.ForeignKey(
        Receta, on_delete=models.PROTECT, null=True, blank=True, related_name="inspecciones",
        db_index=False,  # idx_insp_receta_fecha ya empieza por receta
    )
    # Copia (snapshot) de los valores vigentes al capturar (RN-02). Límites vacíos = sin receta.
    limite_min_aplicado = models.DecimalField("límite mínimo aplicado (°)", max_digits=6, decimal_places=2,
                                              null=True, blank=True)
    limite_max_aplicado = models.DecimalField("límite máximo aplicado (°)", max_digits=6, decimal_places=2,
                                              null=True, blank=True)
    umbral_aplicado = models.DecimalField("umbral de alerta aplicado (°)", max_digits=6, decimal_places=2)
    capturada_en = models.DateTimeField("capturada en")  # momento de la medición, lo envía la cámara
    registrada_en = models.DateTimeField("registrada en", default=timezone.now)  # momento en que llegó al sistema
    # Token que envió la inspección (D-08). Vacío solo en datos de demostración cargados por comando.
    token_ingesta = models.ForeignKey(
        TokenIngesta, on_delete=models.PROTECT, null=True, blank=True, related_name="inspecciones",
        verbose_name="token de ingesta",
    )

    # SC-01: turno de operador vigente en el lote cuando se CAPTURÓ la medición (no cuando llegó).
    # Es una copia, igual que los límites (RN-02, RN-10): cerrar o corregir el turno después no
    # cambia a quién se atribuyó. Vacíos = nadie estaba a cargo del lote («Sin operador asignado»).
    asignacion = models.ForeignKey(
        AsignacionTurno, on_delete=models.PROTECT, null=True, blank=True, related_name="inspecciones",
        verbose_name="turno de operador",
    )
    # Repite asignacion.operador a propósito: indicadores por operador sin JOIN (idx_insp_operador_fecha).
    operador = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
        related_name="inspecciones_a_cargo", verbose_name="operador a cargo",
        db_index=False,  # idx_insp_operador_fecha ya empieza por operador
    )

    objects = InspeccionManager()

    class Meta:
        db_table = "inspeccion"
        verbose_name = "inspección"
        verbose_name_plural = "inspecciones"
        ordering = ["-capturada_en", "-id"]
        constraints = [
            # RN-05 en la base de datos: un reintento de la cámara no duplica la inspección.
            models.UniqueConstraint(fields=["batch", "id_externo"], name="uq_insp_batch_id_externo"),
            # RF-07 / ES2 §6.4: un ángulo fuera de [0, 360) es un dato inválido.
            models.CheckConstraint(
                condition=Q(angulo_grados__gte=0, angulo_grados__lt=360),
                name="ck_insp_angulo_rango",
                violation_error_message="El ángulo debe estar entre 0° y menos de 360°.",
            ),
            # La copia de límites va completa (ambos) o no va (sin receta); si va, mínimo < máximo (RN-01).
            # Los isnull=False son necesarios: en SQL «170 < NULL» da NULL y un CHECK con NULL se acepta.
            models.CheckConstraint(
                condition=(
                    Q(limite_min_aplicado__isnull=True, limite_max_aplicado__isnull=True)
                    | Q(limite_min_aplicado__isnull=False, limite_max_aplicado__isnull=False,
                        limite_min_aplicado__lt=F("limite_max_aplicado"))
                ),
                name="ck_insp_limites_aplicados",
                violation_error_message="Los límites aplicados van los dos (mínimo < máximo) o ninguno.",
            ),
            # SC-01: turno y operador van juntos (los dos o ninguno).
            models.CheckConstraint(
                condition=Q(asignacion__isnull=True, operador__isnull=True)
                | Q(asignacion__isnull=False, operador__isnull=False),
                name="ck_insp_operador_con_turno",
                violation_error_message="El operador a cargo y su turno van juntos, o ninguno.",
            ),
            models.CheckConstraint(
                condition=Q(umbral_aplicado__gte=0),
                name="ck_insp_umbral_no_negativo",
                violation_error_message="El umbral aplicado no puede ser negativo.",
            ),
        ]
        indexes = [
            # ES2 §5.3. Cada índice responde a una consulta concreta:
            # RF-11: resultado más reciente del operador.
            models.Index(F("capturada_en").desc(), name="idx_insp_capturada"),
            # RF-14: historial filtrado por estado.
            models.Index("estado", F("capturada_en").desc(), name="idx_insp_estado_fecha"),
            # RF-16 / RF-17: agregaciones por receta del dashboard.
            models.Index("receta", F("capturada_en").desc(), name="idx_insp_receta_fecha"),
            # SC-01: indicadores y filtro por operador.
            models.Index("operador", F("capturada_en").desc(), name="idx_insp_operador_fecha"),
        ]

    def __str__(self):
        return f"{self.batch} · {self.id_externo} · {self.estado.nombre}"

    @property
    def lote(self):
        """Atajo: la inspección pertenece al lote de su batch."""
        return self.batch.lote

    def save(self, *args, **kwargs):
        self.id_externo = self.id_externo.strip()
        self.estado_origen = self.estado_origen.strip().upper()
        super().save(*args, **kwargs)


class CapturaInspeccion(models.Model):
    """Foto que eligió el dispositivo para esa inspección (Robotic Systems: visualización dual). Opcional.

    Va en una tabla aparte para no tocar la tabla inspeccion, que es inmutable: la foto llega junto con la
    inspección, en la misma transacción, y tampoco se edita después. Se guarda en la base (pocas decenas de KB
    por batch) para que el respaldo de la base incluya también las fotos.
    """

    inspeccion = models.OneToOneField(Inspeccion, on_delete=models.PROTECT, primary_key=True,
                                      related_name="captura")
    imagen = models.BinaryField()
    tipo = models.CharField("tipo MIME", max_length=20)
    ancho = models.PositiveIntegerField()
    alto = models.PositiveIntegerField()
    peso_bytes = models.PositiveIntegerField()

    class Meta:
        db_table = "captura_inspeccion"
        verbose_name = "captura de inspección"
        verbose_name_plural = "capturas de inspección"

    def __str__(self):
        return f"Captura de la inspección {self.inspeccion_id} ({self.ancho}×{self.alto})"
