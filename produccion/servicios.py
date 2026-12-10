"""Servicios del módulo de producción que usan los demás módulos (contrato K-5).

- registrar_evento_lote(): agrega una entrada a la bitácora de un lote (RF-15).
- obtener_o_crear_batch(): la usa la ingesta de inspecciones (Tomás); RN-06.
"""

from django.db import transaction

from .models import Batch, EventoLote, Lote, TipoEventoLote


class LoteCerrado(Exception):
    """RN-06: un lote cerrado no admite inspecciones nuevas."""


def registrar_evento_lote(lote, tipo, detalle="", usuario=None, ocurrido_en=None):
    """Registra un evento en la bitácora del lote. `tipo` es una constante de TipoEventoLote.

    `ocurrido_en` permite fechar el evento en el instante exacto del hecho (p. ej. el relevo de un turno);
    por defecto es ahora.
    """
    campos = {"ocurrido_en": ocurrido_en} if ocurrido_en is not None else {}
    return EventoLote.objects.create(
        lote=lote,
        tipo=TipoEventoLote.objects.get(nombre=tipo),
        detalle=detalle[:255],
        usuario=usuario,
        **campos,
    )


def obtener_o_crear_batch(lote, codigo_externo, timestamp_gatillo):
    """Devuelve el batch del lote con ese código, o lo crea. Rechaza los lotes cerrados (RN-06).

    Un reintento del sistema de captura trae el mismo batch: no se duplica, se reutiliza.
    """
    if not lote.abierto:
        raise LoteCerrado(f"El lote {lote.codigo} está cerrado y no admite inspecciones nuevas.")
    existente = Batch.objects.filter(lote=lote, codigo_externo=codigo_externo.strip()).first()
    if existente is not None:
        return existente
    # Robotic Systems: el batch nuevo recibe el número siguiente del lote. Se bloquea la fila del lote hasta el
    # fin de la transacción de la ingesta, para que dos cámaras a la vez no tomen el mismo número.
    with transaction.atomic():
        Lote.objects.select_for_update().filter(pk=lote.pk).first()
        batch, _creado = Batch.objects.get_or_create(
            lote=lote,
            codigo_externo=codigo_externo.strip(),
            defaults={"timestamp_gatillo": timestamp_gatillo},
        )
    return batch
