"""Servicio de alertas (AlertaService de ES2).

CONTRATO CON LA INGESTA (módulo 4, Tomás). Al recibir una inspección debe:
    1. umbral = AlertaService.obtener_umbral()
       y guardarlo en inspeccion.umbral_aplicado (snapshot, RN-02);
    2. guardar la inspección con su estado y límites aplicados;
    3. llamar AlertaService.evaluar(inspeccion), dentro de la misma transacción.
"""

from django.db import transaction
from django.utils import timezone

from auditoria.servicios import AccionAuditoria, registrar

from .models import Alerta, ParametroSistema, SeveridadAlerta
from .reglas import (
    UMBRAL_POR_DEFECTO,
    mensaje_alerta,
    severidad_alerta,
    validar_umbral,
)

CLAVE_UMBRAL = "umbral_alerta_grados"


def _registrar_auditoria(usuario, clave, anterior, nuevo):
    """RF-20: el cambio de un parámetro queda en la bitácora de auditoría (contrato K-4)."""
    # La clave del parámetro es el nombre del campo: así la bitácora dice qué parámetro cambió.
    registrar(usuario, AccionAuditoria.MODIFICACION, "parametro_sistema",
              antes={clave: anterior}, despues={clave: nuevo})


class AlertaService:
    @staticmethod
    def obtener_umbral():
        """Umbral preventivo vigente, en grados (Decimal).

        La fila la carga la migración alertas/0004; el valor por defecto es solo un respaldo.
        """
        try:
            parametro = ParametroSistema.objects.get(clave=CLAVE_UMBRAL)
        except ParametroSistema.DoesNotExist:
            return UMBRAL_POR_DEFECTO
        try:
            return validar_umbral(parametro.valor)
        except ValueError:  # valor corrupto en la BD: se usa el seguro
            return UMBRAL_POR_DEFECTO

    @staticmethod
    def actualizar_umbral(valor, usuario):
        """CU-12: cambia el umbral. Rige para las inspecciones siguientes."""
        nuevo = validar_umbral(valor)
        with transaction.atomic():
            anterior = AlertaService.obtener_umbral()
            ParametroSistema.objects.update_or_create(
                clave=CLAVE_UMBRAL,
                defaults={"valor": str(nuevo), "modificado_por": usuario},
            )
            _registrar_auditoria(usuario, CLAVE_UMBRAL, str(anterior), str(nuevo))
        return nuevo

    @staticmethod
    def ultimo_cambio_umbral():
        """El ParametroSistema del umbral (o None si faltara la fila). Sin modificado_por = valor inicial."""
        return (
            ParametroSistema.objects.select_related("modificado_por")
            .filter(clave=CLAVE_UMBRAL)
            .first()
        )

    @staticmethod
    def evaluar(inspeccion):
        """Crea la alerta que corresponda a la inspección (o None). Es idempotente."""
        # CAMPOS DE INSPECCION (ajustar aquí si Tomás usa otros nombres)
        severidad = severidad_alerta(
            inspeccion.estado.nombre,
            inspeccion.angulo_grados,
            inspeccion.limite_min_aplicado,
            inspeccion.limite_max_aplicado,
            inspeccion.umbral_aplicado,
        )
        if severidad is None:
            return None
        mensaje = mensaje_alerta(
            severidad,
            inspeccion.angulo_grados,
            inspeccion.limite_min_aplicado,
            inspeccion.limite_max_aplicado,
        )
        alerta, _ = Alerta.objects.get_or_create(
            inspeccion=inspeccion,
            defaults={"severidad": SeveridadAlerta.objects.get(nombre=severidad), "mensaje": mensaje},
        )
        return alerta

    @staticmethod
    def alerta_de(inspeccion):
        """La alerta de una inspección, o None."""
        return Alerta.objects.filter(inspeccion=inspeccion).first()

    @staticmethod
    def visualizar(alerta, usuario):
        """Marca la alerta como vista. Si ya lo estaba, conserva al primero que la vio (RN-07)."""
        Alerta.objects.filter(pk=alerta.pk, visualizada_en__isnull=True).update(
            visualizada_por=usuario, visualizada_en=timezone.now()
        )
        alerta.refresh_from_db()
        return alerta
