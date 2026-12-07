"""Modelos del módulo de auditoría.

Tablas (DER físico): accion_auditoria y evento_auditoria.
Cubre: RF-20 · RN-08 · CU-15 · CP-20 y CP-21.

La bitácora es de SOLO ESCRITURA (RN-08): se puede insertar y consultar, nunca
modificar ni borrar. Se protege en tres capas: este modelo, la ausencia de
pantallas de edición y un trigger en PostgreSQL (migración 0003).
"""

from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.db import models


class AccionAuditoria(models.Model):
    """Catálogo de acciones que se registran (tabla propia, como Rol y EstadoUsuario)."""

    CREACION = "Creación"
    MODIFICACION = "Modificación"
    ACTIVACION = "Activación"
    DESACTIVACION = "Desactivación"
    CIERRE = "Cierre"
    ELIMINACION = "Eliminación"
    EXPORTACION = "Exportación"  # SC-01: datos que salen del sistema (CSV/PDF)
    CONSULTA = "Consulta"        # HU16 · RNF-14: consulta de indicadores por operador (datos personales)

    id = models.SmallAutoField(primary_key=True)
    nombre = models.CharField(max_length=40, unique=True)

    class Meta:
        db_table = "accion_auditoria"
        verbose_name = "acción de auditoría"
        verbose_name_plural = "acciones de auditoría"
        ordering = ["id"]

    def __str__(self):
        return self.nombre


class BitacoraInmutable(Exception):
    """Se lanza al intentar modificar o borrar un evento de auditoría (RN-08)."""


class EventoAuditoriaQuerySet(models.QuerySet):
    """Bloquea las operaciones masivas: Evento.objects.filter(...).update() o .delete()."""

    def update(self, **kwargs):
        raise BitacoraInmutable("La bitácora de auditoría no se puede modificar (RN-08).")

    def delete(self):
        raise BitacoraInmutable("La bitácora de auditoría no se puede borrar (RN-08).")


class EventoAuditoria(models.Model):
    """Una acción administrativa: quién, qué, sobre qué registro, cuándo, desde dónde y qué cambió.

    `entidad` + `entidad_id` es una referencia DÉBIL (ES2 §2.1): no es una llave foránea,
    así que borrar o cambiar el registro auditado nunca arrastra ni invalida su historial.
    """

    id = models.BigAutoField(primary_key=True)
    # PROTECT: un usuario con eventos no se puede borrar (las cuentas se desactivan, no se borran).
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="eventos_auditoria")
    accion = models.ForeignKey(AccionAuditoria, on_delete=models.PROTECT, related_name="eventos")
    entidad = models.CharField(max_length=30)          # nombre de la tabla auditada, p. ej. "usuario"
    entidad_id = models.BigIntegerField(null=True, blank=True)
    # JSONB en PostgreSQL. DjangoJSONEncoder sabe guardar fechas y decimales.
    valor_previo = models.JSONField(null=True, blank=True, encoder=DjangoJSONEncoder)
    valor_nuevo = models.JSONField(null=True, blank=True, encoder=DjangoJSONEncoder)
    ocurrido_en = models.DateTimeField(auto_now_add=True)
    ip_origen = models.GenericIPAddressField(null=True, blank=True)  # INET en PostgreSQL

    objects = EventoAuditoriaQuerySet.as_manager()

    class Meta:
        db_table = "evento_auditoria"
        verbose_name = "evento de auditoría"
        verbose_name_plural = "eventos de auditoría"
        ordering = ["-ocurrido_en", "-id"]
        indexes = [
            # ES2 §5.3: consulta filtrada de auditoría por usuario y fecha (RF-20).
            models.Index(fields=["usuario", "-ocurrido_en"], name="idx_aud_usuario_fecha"),
            # Historial de un registro concreto, p. ej. «todos los cambios del usuario 7».
            models.Index(fields=["entidad", "entidad_id"], name="idx_aud_entidad"),
        ]

    def __str__(self):
        fecha = f"{self.ocurrido_en:%d-%m-%Y %H:%M}"
        return f"{fecha} · {self.usuario} · {self.accion} · {self.entidad} {self.entidad_id or ''}"

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise BitacoraInmutable("Un evento de auditoría ya guardado no se puede modificar (RN-08).")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise BitacoraInmutable("Un evento de auditoría no se puede borrar (RN-08).")
