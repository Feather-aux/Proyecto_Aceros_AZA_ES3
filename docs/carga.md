# Pruebas de carga (Locust)

Observaciones 4 y 14 del docente (ES3): medir concurrencia, latencia, rendimiento y % de errores, y validar
que el monitoreo en tiempo real cumple RF-11 (resultado visible en menos de 3 s) con la aplicación bajo carga.

## Qué simula `carga/locustfile.py`

| Usuario | Peso | Qué hace | Ritmo |
|---|---|---|---|
| `Camara` | 2 | `POST /api/v1/inspecciones` (CU-13) | 1 por segundo cada una |
| `Operador` | 6 | Pantalla de monitoreo: `GET /monitoreo/ultimo/` y a veces `/monitoreo/` (CU-03) | cada 2 s, como la pantalla |
| `Supervisor` | 2 | Historial, indicadores y trazabilidad (CU-05 a CU-08) | cada 5 a 15 s |
| `Vigia` | 1 fijo | Envía una inspección a su lote y consulta el monitoreo cada 200 ms hasta verla | cada 5 s |

La fila **«VIGIA visible en monitoreo»** es la demora de RF-11 medida bajo carga: desde que la cámara envía
hasta que el monitoreo la devuelve. Lo que ve la persona en el peor caso es esa demora más el intervalo de
refresco de la pantalla (2 s).

**Criterios de aceptación** (Locust termina con código 1 si no se cumplen):

- errores < 1 %;
- p95 de «Monitoreo: último (JSON)», de «API ingesta» y del vigía < 1000 ms (así, 1 s + 2 s de refresco < 3 s).

## Cómo ejecutarla

1. Instalar Locust (no va a producción): `pip install -r requirements-carga.txt`.
2. Preparar la base **una vez** (en Azure: consola de Container Apps o una terminal con `ARCHIVO_ENV=.env.nube`):

   ```powershell
   $env:CARGA_CLAVE = "<clave larga solo para estas cuentas>"
   python manage.py preparar_carga
   ```

   Crea con prefijo `CARGA-` una receta, dos lotes, una cuenta Operador, una Supervisor y un token, y muestra
   las variables `$env:CARGA_*` que hay que pegar en la terminal donde se ejecuta Locust.
3. Ejecutar (desde la carpeta del proyecto, con las variables definidas):

   ```powershell
   locust -f carga/locustfile.py --host https://aceros-aza.happyglacier-710db161.canadacentral.azurecontainerapps.io --headless -u 50 -r 5 -t 5m `
          --csv carga/resultados/azure_50 --html carga/resultados/azure_50.html
   ```

   Escenarios sugeridos: 10, 50 y 100 usuarios (carga normal, alta y estrés). Para el estrés, subir `-u` hasta
   que aparezcan errores o el p95 supere 1 s: ese es el límite con 0,5 vCPU y 1 GiB por réplica (Container Apps).
4. Los resultados quedan en `carga/resultados/` (Git los ignora). Para el informe, adjuntar el HTML.

## Corrida de verificación local (7-12-2026)

Servidor de desarrollo (`runserver`) en el contenedor de trabajo, 30 usuarios durante 60 s. Solo comprueba que
el escenario funciona: **no** representa el rendimiento de Azure.

| Petición | Solicitudes | Errores | p50 (ms) | p95 (ms) |
|---|---|---|---|---|
| API ingesta | 366 | 0 | 180 | 380 |
| Monitoreo: último (JSON) | 459 | 0 | 140 | 280 |
| VIGIA visible en monitoreo (RF-11) | 12 | 0 | 120 | 528 |
| Login (enviar) | 24 | 0 | 1700 | 2300 |
| Total | 980 | 0 % | 160 | 400 |

El login es lento a propósito: el hash de la contraseña (PBKDF2) está hecho para costar tiempo y dificultar
los ataques de fuerza bruta. Ocurre una vez por sesión.
