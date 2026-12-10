# Simulador del sistema de captura

Módulo 7 del Plan ES3. Reemplaza a la cámara de la planta: genera resultados de inspección y los envía a la
API de ingesta (`docs/api_ingesta.md`). Cubre RNF-12 (no perder mediciones si se corta la red) y la prueba
manual CP-36.

El simulador es un programa **externo** al sistema web: no usa Django y se comunica solo por HTTP. Solo
necesita Python 3, así que puede correr en otro computador.

## Preparación (una vez)

1. Servidor corriendo: `python manage.py runserver`.
2. Un lote **abierto** creado en la gestión de lotes (Administrador). Anota su código y los límites de su receta.
3. Un token de ingesta:

```bash
python manage.py crear_token_ingesta "Simulador planta"
```

4. Guarda el token en una variable de entorno (así no queda en el historial de la terminal):

```powershell
$env:SIMULADOR_TOKEN = "<token>"
```

## Uso

Una inspección cada 3 segundos para el lote `L-001` con receta de 170° a 190°:

```bash
python -m simulador --lote L-001 --limite-min 170 --limite-max 190 --pausa 3
```

Se detiene con **Ctrl+C**. Cada línea muestra el batch, el ángulo y el resultado del envío:

```
[19:30:01] Simulador -> http://127.0.0.1:8000/api/v1/inspecciones · lote L-001 · límites 170–190° · cola cola_simulador.sqlite3 (0 pendientes)
[19:30:01] B-000001 183.41° (OK) encolada
[19:30:01]   -> 1 enviada(s) · cola: 0 · HTTP 201 · inspección 41 Aprobado
[19:30:04] B-000002 195.12° (NOK) encolada
[19:30:04]   -> 1 enviada(s) · cola: 0 · HTTP 201 · inspección 42 Rechazado
```

| Opción | Para qué | Por defecto |
|---|---|---|
| `--url` | Dirección del sistema (local o Azure) | `http://127.0.0.1:8000` |
| `--token` | Token de ingesta (mejor la variable `SIMULADOR_TOKEN`) | — |
| `--lote`, `--limite-min`, `--limite-max` | Lote abierto y límites de su receta | — |
| `--pausa` | Segundos entre inspecciones | 60 (≈1 batch por minuto, supuesto ES1) |
| `--cantidad` | Cuántas generar; 0 = sin fin | 0 |
| `--rechazo`, `--cercano` | Proporción de rechazos y de aprobados cerca del límite | 0.08 y 0.12 |
| `--sin-imagen` | No enviar la foto sintética de cada captura (por defecto se envía una imagen de ~10 KB del plato con la cabeza del alambrón en el ángulo medido, marcada «SIMULADA») | se envía |
| `--semilla` | Repetir exactamente la misma simulación | aleatoria |
| `--cola` | Archivo de la cola local | `cola_simulador.sqlite3` |
| `--solo-enviar` | No generar; solo enviar lo pendiente | — |
| `--estado` | Mostrar la cola y salir | — |

**Reiniciar es seguro:** la cola guarda el último batch generado por lote. Al volver a ejecutar, el simulador
sigue en el número siguiente; no repite batches (que la API rechazaría como duplicados).

**Conflictos (`CONFLICTO(S)` y `ATENCIÓN`):** el contador vive en el archivo de la cola. Si se usa otro archivo
(se borró `cola_simulador.sqlite3`, se ejecutó desde otra carpeta o desde otro computador) en un lote que ya
recibió mediciones del simulador, se repetirían los códigos `B-000001`, `B-000002`… La API responde 409 y esas
mediciones **no se guardan**. El simulador lo detecta (un 409 en el primer envío no es un reintento), no las da
por enviadas, las registra en la tabla `descartado` de la cola y muestra una línea `ATENCIÓN`. Solución: usar un
lote nuevo para la simulación o conservar siempre el mismo archivo de cola.

Los datos de demostración (`generar_datos_demo`) usan códigos `DEMO-B-000001…`, distintos de los del simulador:
se puede simular sin problema sobre un lote `DEMOSIM-` abierto, como `DEMOSIM-L-002`.

## Qué pasa si se corta la red (RNF-12)

Cada resultado se guarda en `cola_simulador.sqlite3` **antes** de enviarse y sale de ahí solo cuando la API lo
confirma. Si no hay conexión, se queda en la cola y la línea dice `SIN CONEXIÓN · cola: N`. Al volver la red, los
pendientes se envían en el orden en que se capturaron. Si una medición ya había llegado (un reintento), la API
responde 409, el simulador la da por entregada y no se duplica.

Para revisar la cola sin enviar nada:

```bash
python -m simulador --estado
```

## Prueba manual CP-36: resiliencia ante corte de conectividad

**Objetivo (ES2):** comprobar que un corte de red del simulador no pierde mediciones (RNF-12).

| # | Acción | Resultado esperado |
|---|---|---|
| 1 | En pgAdmin, contar las inspecciones del lote: `SELECT COUNT(*) FROM inspeccion i JOIN batch b ON b.id = i.batch_id JOIN lote l ON l.id = b.lote_id WHERE l.codigo = 'L-001';` | Anotar el número inicial **N0** |
| 2 | Iniciar el simulador con `--pausa 3` | Cada línea dice `HTTP 201`, `cola: 0` |
| 3 | Cortar la conexión: detener el servidor (Ctrl+C en `runserver`) o, si el servidor está en otro equipo, desconectar el Wi-Fi/cable | Las líneas pasan a `SIN CONEXIÓN · cola: 1, 2, 3…`; el simulador sigue generando |
| 4 | Esperar al menos 5 mediciones encoladas. Anotar los batches generados durante el corte | La cola crece una por cada medición |
| 5 | (Opcional) Cerrar el simulador con Ctrl+C y volver a abrirlo | Al iniciar muestra `(K pendientes)`: la cola sobrevivió al cierre |
| 6 | Restablecer la conexión (volver a `runserver` o reconectar la red) | En la siguiente medición la línea dice `K+1 enviada(s) · cola: 0` |
| 7 | Detener el simulador y repetir la consulta del paso 1 | **N final = N0 + total de mediciones generadas**; ninguna falta |
| 8 | Revisar el historial de inspecciones del lote | Los batches del corte aparecen con su hora de captura original y en orden |
| 9 | `python -m simulador --estado` | `0 pendientes` |

Registrar fecha, responsable, N0, mediciones generadas, N final y capturas de pantalla de los pasos 3, 6 y 8.

La misma lógica está automatizada en `tests/test_simulador_cola.py::test_corte_de_red_y_recuperacion_contra_la_api_real`.
