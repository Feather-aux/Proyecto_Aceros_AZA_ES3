"""Gestión de lotes por el Administrador (CU-14 · RF-10 · HU12 · CP-19).

Reglas:
- Un lote se crea con una receta HABILITADA (RN-03). La receta no se cambia después:
  el lote la conserva aunque se deshabilite.
- Al crear un lote queda abierto, con su turno calculado y el evento «Apertura».
- Cerrar un lote registra la fecha de cierre y el evento «Cierre». Un lote cerrado no
  admite inspecciones nuevas (RN-06, lo revisa obtener_o_crear_batch).
- Un lote con batches no se elimina: perdería la trazabilidad de sus inspecciones
  (RN-06, CP-19). Solo se puede eliminar un lote creado por error, todavía sin batches.
- Cada operación queda en la bitácora de auditoría (RF-20), en la misma transacción.
"""

from django.db import transaction
from django.utils import timezone

from auditoria.servicios import AccionAuditoria, instantanea, registrar

from .models import EstadoLote, Lote, TipoEventoLote
from .servicios import registrar_evento_lote

CAMPOS_AUDITADOS = ["codigo", "receta", "turno", "fecha_inicio", "fecha_cierre", "estado", "usuario"]


class OperacionNoPermitida(Exception):
    """Una regla de negocio impide la operación. El mensaje se muestra al Administrador."""


def crear_lote(codigo, receta, usuario, por, request=None):
    """Abre un lote nuevo con una receta habilitada. `usuario` es el operador a cargo (opcional)."""
    if not receta.habilitada:
        raise OperacionNoPermitida(f"La receta {receta.codigo} está deshabilitada: no admite lotes nuevos.")

    with transaction.atomic():
        lote = Lote.objects.create(codigo=codigo, receta=receta, usuario=usuario)
        registrar_evento_lote(lote, TipoEventoLote.APERTURA, usuario=por)
        registrar(por, AccionAuditoria.CREACION, "lote", lote.pk,
                  despues=instantanea(lote, CAMPOS_AUDITADOS), request=request)
    return lote


def cerrar_lote(lote, por, request=None):
    """Cierra el lote: desde ahora no admite inspecciones nuevas (RN-06)."""
    if not lote.abierto:
        raise OperacionNoPermitida(f"El lote {lote.codigo} ya está cerrado.")

    with transaction.atomic():
        antes = instantanea(lote, ["estado", "fecha_cierre"])
        lote.estado = EstadoLote.objects.get(nombre=EstadoLote.CERRADO)
        lote.fecha_cierre = timezone.now()
        lote.save(update_fields=["estado", "fecha_cierre"])
        registrar_evento_lote(lote, TipoEventoLote.CIERRE, usuario=por)
        registrar(por, AccionAuditoria.CIERRE, "lote", lote.pk,
                  antes=antes, despues=instantanea(lote, ["estado", "fecha_cierre"]), request=request)
    return lote


def eliminar_lote(lote, por, request=None):
    """Elimina un lote creado por error. Si ya tiene batches, no se puede (RN-06, CP-19)."""
    if lote.batches.exists():
        raise OperacionNoPermitida(
            f"El lote {lote.codigo} tiene batches registrados: no se puede eliminar sin perder "
            "su trazabilidad. Ciérralo en vez de eliminarlo."
        )

    with transaction.atomic():
        antes = instantanea(lote, CAMPOS_AUDITADOS)
        pk = lote.pk
        lote.eventos.all().delete()  # su bitácora propia (Apertura) no tiene sentido sin el lote
        lote.delete()
        # La auditoría conserva la foto completa: queda constancia de que el lote existió.
        registrar(por, AccionAuditoria.ELIMINACION, "lote", pk, antes=antes, request=request)
