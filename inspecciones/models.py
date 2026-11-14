"""Modelos del módulo inspecciones (módulo 6 del Plan ES3, Tomás).

Tablas hasta ahora: estado_inspeccion, estado_token_ingesta y token_ingesta.
Cubre: RF-06 · RF-08 · RN-04 · CU-13 · D-08 del Plan ES3.

El modelo Inspeccion se agrega en el paso siguiente: necesita la clave foránea
hacia TokenIngesta (D-08), por eso el token se crea primero.
"""

from django.db import models
from django.utils import timezone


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
