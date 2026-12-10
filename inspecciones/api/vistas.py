"""POST /api/v1/inspecciones: recepción de resultados del sistema de captura (CU-13).

Respuestas (plan ES3, módulo 6 y contrato K-7):
    201 Created       inspección registrada: {id, estado, ..., alertas[]}
    400 Bad Request   dato faltante o inválido, lote inexistente o cerrado: {campo: [mensaje]}
    401 Unauthorized  token ausente, inexistente o revocado
    409 Conflict      la inspección ya estaba registrada (RN-05): {codigo, idExistente}

La vista solo traduce HTTP; las reglas están en servicios_ingesta.registrar_inspeccion().
"""

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from ..servicios_ingesta import InspeccionDuplicada, LoteCerrado, LoteInexistente, registrar_inspeccion
from .autenticacion import EsSistemaCaptura, TokenIngestaAuthentication
from .serializadores import AlertaSalidaSerializer, InspeccionEntradaSerializer, InspeccionSalidaSerializer


class InspeccionIngestaView(APIView):
    authentication_classes = [TokenIngestaAuthentication]
    permission_classes = [EsSistemaCaptura]

    def post(self, request):
        entrada = InspeccionEntradaSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)  # 400 con el campo inválido (RF-07, CP-06)
        datos = entrada.validated_data

        try:
            resultado = registrar_inspeccion(
                codigo_lote=datos["codigoLote"],
                codigo_batch=datos["codigoBatch"],
                id_externo=datos["idExterno"],
                angulo_grados=datos["anguloGrados"],
                capturada_en=datos["timestampCaptura"],
                estado_origen=datos["estadoOrigen"],
                token=request.auth,  # D-08: la inspección guarda qué token la envió
                captura=datos.get("imagenBase64"),  # Robotic Systems: foto opcional, ya validada
            )
        except InspeccionDuplicada as error:
            # RN-05: el cliente puede dar el envío por hecho; se informa cuál es la inspección guardada.
            return Response(
                {"codigo": "DUPLICADO", "detalle": str(error), "idExistente": error.existente.pk},
                status=status.HTTP_409_CONFLICT,
            )
        except (LoteInexistente, LoteCerrado) as error:
            # Reintentar no sirve: es un dato que el cliente debe corregir (400, como cualquier campo inválido).
            return Response({"codigoLote": [str(error)]}, status=status.HTTP_400_BAD_REQUEST)

        cuerpo = InspeccionSalidaSerializer(resultado.inspeccion).data
        cuerpo["alertas"] = AlertaSalidaSerializer(resultado.alertas, many=True).data
        return Response(cuerpo, status=status.HTTP_201_CREATED)
