# API de ingesta de inspecciones

Contrato K-7 del Plan ES3. Lo usan el sistema de captura, el simulador (módulo 7) y las pruebas de carga (módulo 8).
Cubre CU-13, RF-06, RF-07, RF-08, RN-05 y RN-06.

## Resumen

| | |
|---|---|
| Método y ruta | `POST /api/v1/inspecciones` (sin barra final) |
| Formato | JSON (`Content-Type: application/json`) |
| Autenticación | `Authorization: Token <token>` |
| Respuestas | `201` creada · `400` dato inválido · `401` token inválido · `409` duplicado |

## Obtener un token

Los tokens se crean por consola. El token se muestra **una sola vez**: en la base de datos solo queda su hash (SHA-256).

```bash
python manage.py crear_token_ingesta "Simulador planta"
```

Para dejar sin efecto un token (por ejemplo, si se filtró), se revoca por su id. Un token nunca se borra: las inspecciones que envió siguen asociadas a él (D-08).

```bash
python manage.py crear_token_ingesta --revocar 3
```

## Petición

```http
POST /api/v1/inspecciones
Authorization: Token 3q8rXk...
Content-Type: application/json

{
  "idExterno": "I-000123",
  "codigoLote": "L-001",
  "codigoBatch": "B-0042",
  "anguloGrados": 181.25,
  "timestampCaptura": "2026-11-14T15:02:10-03:00",
  "estadoOrigen": "OK"
}
```

| Campo | Tipo | Obligatorio | Reglas |
|---|---|---|---|
| `idExterno` | texto | sí | Máx. 60. Identifica la inspección dentro del batch (RN-05). |
| `codigoLote` | texto | sí | Máx. 30. Lote existente y abierto. No distingue mayúsculas. |
| `codigoBatch` | texto | sí | Máx. 40. Si el batch no existe en el lote, se crea. |
| `anguloGrados` | número | sí | Entre 0 y menos de 360, con máx. 2 decimales. |
| `timestampCaptura` | fecha ISO 8601 | sí | Momento de la medición. Incluir la zona horaria (`-03:00` o `Z`). Sin zona se asume hora de Santiago. |
| `estadoOrigen` | texto | no | Máx. 12. Estado que informó el equipo de visión. Solo referencia: el estado oficial lo calcula el sistema. |
| `imagenBase64` | texto | no | Foto elegida de la ráfaga (Robotic Systems, 9-12-2026): JPEG o PNG en base64 (se acepta también una *data URL*), máx. 500 KB y 4096 px por lado. Se muestra en el monitoreo junto al gráfico del ángulo. Si no es una imagen válida, responde 400 y no se guarda nada. |

La respuesta 201 incluye `conImagen` (`true` si se guardó la foto).

La receta **no** se envía: se usa la receta del lote. Si está deshabilitada, la inspección queda `Sin receta` (RN-04).

## Respuestas

### 201 Created

```json
{
  "id": 1532,
  "idExterno": "I-000123",
  "estado": "Rechazado",
  "anguloGrados": 195.0,
  "limiteMinAplicado": 170.0,
  "limiteMaxAplicado": 190.0,
  "registradaEn": "2026-11-14T15:02:10.512345-03:00",
  "alertas": [
    {"severidad": "Crítica", "mensaje": "Rechazado: 195,00° está fuera del rango 170,00° – 190,00°."}
  ]
}
```

- `estado`: `Aprobado`, `Rechazado` o `Sin receta`.
- `limiteMinAplicado` y `limiteMaxAplicado`: copia de los límites con que se evaluó (RN-02). `null` si es `Sin receta`.
- `alertas`: vacía, o una alerta `Crítica` (rechazo) o `Advertencia` (aprobado cerca del límite).

### 400 Bad Request

Un objeto con el nombre de cada campo con problemas y sus mensajes (RF-07):

```json
{"anguloGrados": ["El ángulo debe ser menor que 360."]}
```

```json
{"codigoLote": ["El lote L-001 está cerrado y no admite inspecciones nuevas."]}
```

No sirve reintentar: hay que corregir el dato.

### 401 Unauthorized

El token falta, no existe o está revocado. El mensaje es el mismo en los tres casos.

```json
{"detail": "Token de ingesta inválido o revocado."}
```

### 409 Conflict

La inspección ya estaba registrada (mismo `codigoLote`, `codigoBatch` e `idExterno`, RN-05): no se guarda una segunda copia.

- Si es un **reintento** (el cliente ya la había enviado y no supo si llegó), el cliente **puede dar el envío por hecho**.
- Si llega en el **primer envío**, la medición nueva **no se guardó**: otra fuente ya usaba ese lote, batch e
  identificador. El simulador lo registra como **conflicto** y lo avisa (ver `docs/simulador.md`).

```json
{"codigo": "DUPLICADO", "detalle": "...", "idExistente": 1532}
```

## Qué hacer en el cliente

| Respuesta | Acción del simulador |
|---|---|
| `201` | Envío completo. |
| `409` | En un reintento: envío completo (ya estaba guardado). En el primer envío: conflicto, la medición no se guardó. |
| `400` | Descartar y registrar el error: reintentar no lo arregla. |
| `401` | Detener el envío y revisar el token. |
| Sin respuesta, `5xx` | Guardar en la cola local y reintentar (RNF-12). Gracias al `409`, reintentar nunca duplica. |

## Ejemplo con curl

```bash
curl -X POST http://127.0.0.1:8000/api/v1/inspecciones -H "Authorization: Token <token>" -H "Content-Type: application/json" -d "{\"idExterno\":\"I-1\",\"codigoLote\":\"L-001\",\"codigoBatch\":\"B-1\",\"anguloGrados\":180.5,\"timestampCaptura\":\"2026-11-14T15:00:00-03:00\"}"
```
