"""Formato JSON de la API de ingesta (RF-06 · RF-07 · CP-06 · contrato K-7).

Los nombres JSON van en camelCase, como en el diagrama de la ES2 (Figura 5):
idExterno, codigoLote, codigoBatch, anguloGrados, timestampCaptura y estadoOrigen.
Si un dato falta o no sirve, DRF responde 400 indicando el campo (RF-07).
"""

from decimal import Decimal

from rest_framework import serializers

from ..capturas import CapturaInvalida, decodificar

# Mismos tamaños que las columnas de la base de datos: lo que pasa aquí, cabe allá.
ANGULO_MAXIMO = Decimal("360")  # se acepta [0, 360), igual que ck_insp_angulo_rango


class InspeccionEntradaSerializer(serializers.Serializer):
    """Lo que envía el sistema de captura."""

    idExterno = serializers.CharField(max_length=60)
    codigoLote = serializers.CharField(max_length=30)
    codigoBatch = serializers.CharField(max_length=40)
    anguloGrados = serializers.DecimalField(max_digits=6, decimal_places=2, min_value=Decimal("0"))
    timestampCaptura = serializers.DateTimeField()
    estadoOrigen = serializers.CharField(max_length=12, required=False, allow_blank=True, default="")
    # Robotic Systems (9-12-2026): foto elegida de la ráfaga, en base64 (JPEG o PNG, máx. 500 KB). Opcional.
    imagenBase64 = serializers.CharField(required=False, allow_blank=True, default="", trim_whitespace=True,
                                         max_length=700_000)

    def validate_imagenBase64(self, valor):
        """Devuelve (bytes, tipo, ancho, alto) o None si no vino imagen."""
        if not valor:
            return None
        try:
            return decodificar(valor)
        except CapturaInvalida as error:
            raise serializers.ValidationError(str(error)) from None

    def validate_anguloGrados(self, valor):
        if valor >= ANGULO_MAXIMO:
            raise serializers.ValidationError("El ángulo debe ser menor que 360.")
        return valor


class AlertaSalidaSerializer(serializers.Serializer):
    severidad = serializers.CharField(source="severidad.nombre")
    mensaje = serializers.CharField()


class InspeccionSalidaSerializer(serializers.Serializer):
    """Respuesta 201 de la ES2 (Figura 5): {id, estado, alertas[]}, más los datos útiles al cliente."""

    id = serializers.IntegerField()
    idExterno = serializers.CharField(source="id_externo")
    estado = serializers.CharField(source="estado.nombre")
    anguloGrados = serializers.DecimalField(source="angulo_grados", max_digits=6, decimal_places=2)
    limiteMinAplicado = serializers.DecimalField(source="limite_min_aplicado", max_digits=6, decimal_places=2)
    limiteMaxAplicado = serializers.DecimalField(source="limite_max_aplicado", max_digits=6, decimal_places=2)
    registradaEn = serializers.DateTimeField(source="registrada_en")
    conImagen = serializers.SerializerMethodField()

    def get_conImagen(self, inspeccion):
        return hasattr(inspeccion, "captura")
