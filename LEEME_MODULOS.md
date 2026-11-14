# Módulos 5 (Alertas y umbral) y 7 (Monitoreo e historial) — Miguel

Probado en un proyecto espejo con Django 6.1, incluyendo la app `inspecciones` real de Tomás
(commit `c41d2a5`): 99 pruebas pasan (14 de Tomás, el resto mías) y las páginas cargan con datos de demostración.
No pude probarlo contra tu PostgreSQL ni con el login real de Gustavo (usé una copia mínima de tu proyecto).

**Versión 2 (alineada con `EstadoInspeccion` de Tomás).** Los estados ahora son los de su catálogo
(`"Aprobado"`, `"Rechazado"`, `"Sin receta"`), la inspección los guarda como clave foránea y mis reglas
reutilizan sus constantes. El modelo `Inspeccion` real aún no existe, así que `provisorio/` sigue,
pero ya imita su forma (`inspeccion.estado.nombre`).

## 1. Qué contiene

| Carpeta | Qué es |
|---|---|
| `alertas/` | Módulo 5: modelos `Alerta` y `ParametroSistema`, `AlertaService`, reglas puras, vistas de alertas y umbral. |
| `monitoreo/` | Módulo 7: monitoreo en curso (con refresco cada 3 s) e historial con filtros. No define modelos. |
| `provisorio/` | **Temporal.** Modelos falsos de Receta, Lote, Batch e Inspeccion + comando de datos de demo. No va a `main`. |
| `templates/layout/` | Menú y plantilla común (`app.html`). Las demás páginas heredan de ella; ella hereda del `base.html` de Gustavo. |
| `templates/403.html` | Página de acceso no autorizado. |
| `static/js/monitoreo.js` | Refresco automático. |
| `tests/` | 5 archivos nuevos. No modifican los de Gustavo. |

## 2. Instalación (desde la carpeta del proyecto, con la rama `monitoreo-alertas`)

1. Copia el contenido de esta carpeta a la raíz del proyecto (donde está `manage.py`), respetando las carpetas.
2. En `aceros_aza/settings.py`, `INSTALLED_APPS` debe quedar así (después de traer lo de Tomás ya trae `inspecciones`):
   ```python
   'usuarios',
   'inspecciones',   # Tomás
   'alertas',
   'monitoreo',
   'provisorio',     # TEMPORAL
   ```
3. En `aceros_aza/urls.py`, agrega dentro de `urlpatterns`:
   ```python
   path("monitoreo/", include("monitoreo.urls")),
   path("alertas/", include("alertas.urls")),
   ```
4. En `templates/usuarios/inicio.html`, agrega esta línea justo después de `{% block contenido %}`:
   ```
   {% include "layout/menu.html" %}
   ```
5. Migraciones y datos de demo.
   **Si ya instalaste la versión anterior**, primero resetea mis tablas temporales
   (cambió `provisorio.Inspeccion.estado` de texto a clave foránea):
   ```powershell
   python manage.py migrate alertas zero
   python manage.py migrate provisorio zero
   ```
   y borra `alertas/migrations/0001_initial.py` y `provisorio/migrations/0001_initial.py`. Luego:
   ```powershell
   python manage.py makemigrations provisorio alertas
   python manage.py migrate
   python manage.py cargar_datos_demo --borrar --clave-usuarios-demo "UnaClaveLarga123"
   python manage.py runserver
   ```
   El último argumento crea `operador.demo@aza.cl` y `supervisor.demo@aza.cl` con esa clave (solo desarrollo). Tu usuario administrador sigue funcionando.
6. Pruebas: `python -m pytest`

## 3. Qué probar en el navegador

- `/monitoreo/`: último resultado, con el color del estado y el aviso de alerta. Se actualiza solo cada 3 s. Para verlo cambiar, agrega una inspección desde `python manage.py shell` o recarga los datos de demo.
- `/monitoreo/historial/`: filtros por fecha, lote, receta y estado, y el botón "Ver detalle".
- `/alertas/`: pendientes por defecto, con "Marcar como visualizada".
- `/alertas/umbral/`: solo Supervisor y Administrador.
- Entra como `operador.demo@aza.cl`: el historial y las alertas se limitan a su turno, y el umbral da 403.

## 3.1 Subir a GitHub (GitHub Desktop)

1. Antes de hacer commit revisa la lista de archivos: deben ser solo los de esta tabla más `settings.py`, `urls.py` e `inicio.html`. Si aparece `.env` o `.venv`, **no hagas commit**.
2. Mensaje sugerido: `Agrega módulos de monitoreo, historial, alertas y umbral (datos provisorios)`.
3. Commit y luego *Publish branch*. Esto sube la rama, no toca `main`.
4. **No abras el Pull Request hasta hacer el cambio de la sección 4**, porque `provisorio` no debe llegar a `main`.

## 4. Cuando existan `Inspeccion` (Tomás) y Receta / Lote / Batch (Gustavo)

Según la documentación de Tomás, el plan no permite una clave foránea hacia una app que aún no tiene su primera
migración en `main`. Por eso `alertas` (que apunta a `Inspeccion`) tampoco debe llegar a `main` antes de eso.

**Ya hecho (versión 2):** estado como catálogo (`inspeccion.estado.nombre`), constantes `EstadoInspeccion`,
filtro de historial por estado del catálogo, y datos de demo calculados con su `calcular_estado()` real.

**Falta, en tu rama y antes del Pull Request:**

1. Trae lo de Tomás y Gustavo (*Branch → Update from main*).
2. `monitoreo/origen.py`: cambia `from provisorio.models import ...` por los modelos reales
   (`Inspeccion`, `Lote`, `Receta`). La línea de `EstadoInspeccion` ya es la real.
3. `alertas/models.py`: cambia `INSPECCION_MODELO` por `"inspecciones.Inspeccion"`.
4. Ajusta nombres de campos solo si difieren, buscando `CAMPOS DE INSPECCION` en
   `monitoreo/selectores.py`, `monitoreo/presentacion.py`, `alertas/servicios.py` y `tests/datos_monitoreo.py`.
   Campos que espero: `angulo`, `capturada_en`, `batch`, `receta`, `estado` (FK), `limite_min_aplicado`,
   `limite_max_aplicado`, `umbral_aplicado`.
5. Quita `provisorio` de `INSTALLED_APPS`, borra la carpeta `provisorio/` y `alertas/migrations/0001_initial.py`.
6. `python manage.py migrate alertas zero` (en tu base local), luego `makemigrations alertas` y `migrate`.
7. `python -m pytest` y revisa que todo pase.

## 5. Contratos con los otros módulos

**Con Tomás (ingesta, `AlertaService`).** Al recibir una inspección debe:
```python
from alertas.servicios import AlertaService

umbral = AlertaService.obtener_umbral()            # Decimal, en grados
# ... crear la inspección con estado, limite_min_aplicado, limite_max_aplicado
#     y umbral_aplicado = umbral
AlertaService.evaluar(inspeccion)                  # crea la alerta si corresponde (idempotente)
# El estado lo da su calcular_estado(); mis reglas reciben ese mismo texto (inspeccion.estado.nombre).
```
Nombres que esperan mis servicios en `Inspeccion`: `estado` (clave foránea a `EstadoInspeccion`), `angulo`, `capturada_en`, `batch`, `receta`, `limite_min_aplicado`, `limite_max_aplicado`, `umbral_aplicado`.

**Con Gustavo (auditoría).** `AlertaService.actualizar_umbral()` tiene un `_registrar_auditoria()` vacío en `alertas/servicios.py`. Cuando exista `registrar_auditoria()`, se llama desde ahí. Mientras tanto, `parametro_sistema` guarda quién y cuándo hizo el último cambio.

**Control de acceso.** Usé un decorador propio, `alertas/permisos.py::rol_requerido`. Si el módulo 1 de Gustavo trae el suyo, se reemplaza ese archivo.

## 6. Decisiones que conviene confirmar con el equipo

1. **Umbral en grados, no en porcentaje.** HU10 habla de "5% a 8%", pero el DER de la ES2 guarda `umbral_aplicado` en grados y el mockup también. Implementé grados (por defecto 2°, entre 0 y 10). Hay que corregir la HU10 o cambiar el criterio.
2. **Tres roles.** El umbral lo configuran Supervisor y Administrador (HU10 / RF-19). El mockup tenía cinco roles.
3. **Turnos.** No hay tabla de turnos en la ES2. Supuse 3 turnos de 8 h (06–14, 14–22, 22–06) en `monitoreo/turnos.py`. Es un supuesto académico y debe marcarse así en el informe.
4. **El operador solo ve su turno**, tanto en historial como en alertas (la matriz RBAC de la ES2 solo lo dice para el historial). Se aplicó a alertas para evitar enlaces a registros que no puede abrir.
5. **"Lote activo"** = lote con estado abierto. Con varios lotes abiertos se muestra el resultado más reciente de todos, o el del lote elegido en el selector.
6. **Alerta cercana** solo aplica a resultados aprobados con límites; las inspecciones "Sin receta" nunca generan alerta.
7. **Texto del estado:** se muestra tal como está en el catálogo ("Sin receta"). La ES1 lo escribe "Sin Receta"; conviene unificarlo.

## 7. Pendientes que no están en esta entrega

- HU04: registrar la alerta en la bitácora de eventos del batch (depende del módulo 3 de Gustavo).
- Módulos 8 (dashboard y trazabilidad) y 9 (exportación).
- Pruebas manuales CP-31 a 33 (legibilidad, daltonismo, responsive).
- La plantilla no se probó en navegador real: revisa visualmente las 4 pantallas antes de la demo.
