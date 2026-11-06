# Módulos 5 (Alertas y umbral) y 7 (Monitoreo e historial)

Probado en un proyecto espejo con Django 6.1: 80 pruebas pasan y las páginas cargan con datos de demostración.

## 1. Qué contiene

| Carpeta | Qué es |
|---|---|
| `alertas/` | Módulo 5: modelos `Alerta` y `ParametroSistema`, `AlertaService`, reglas puras, vistas de alertas y umbral. |
| `monitoreo/` | Módulo 7: monitoreo en curso (con refresco cada 3 s) e historial con filtros. No define modelos. |
| `provisorio/` | **Temporal.** Modelos falsos de Receta, Lote, Batch e Inspeccion + comando de datos de demo. No va a `main`. |
| `templates/layout/` | Menú y plantilla común (`app.html`). Las demás páginas heredan de ella; ella hereda del `base.html` del Gustavo. |
| `templates/403.html` | Página de acceso no autorizado. |
| `static/js/monitoreo.js` | Refresco automático. |
| `tests/` | 5 archivos nuevos. No modifican los del Gustavo. |

## 2. Pruebas y navegacion por los templates

1. Migraciones y datos de demo:
   ```powershell
   python manage.py makemigrations provisorio alertas
   python manage.py migrate
   python manage.py cargar_datos_demo --clave-usuarios-demo "UnaClaveLarga123"
   python manage.py runserver
   ```
   El último argumento crea `operador.demo@aza.cl` y `supervisor.demo@aza.cl` con esa clave: "UnaClaveLarga123" (solo desarrollo). el usuario administrador sigue funcionando.

2. Pruebas: `python -m pytest`

## 3. Qué probar en el navegador

- `/monitoreo/`: último resultado, con el color del estado y el aviso de alerta. Se actualiza solo cada 3 s. Para verlo cambiar, agrega una inspección desde `python manage.py shell` o recarga los datos de demo.
- `/monitoreo/historial/`: filtros por fecha, lote, receta y estado, y el botón "Ver detalle".
- `/alertas/`: pendientes por defecto, con "Marcar como visualizada".
- `/alertas/umbral/`: solo Supervisor y Administrador.
- Entra como `operador.demo@aza.cl`: el historial y las alertas se limitan a su turno, y el umbral da 403.

## 4. Cuando Tomás suba el modelo de inspecciones:

Haz esto en tu rama, antes del Pull Request:

1. Trae lo de Tomás y Gustavo a tu rama (*Branch → Update from main*).
2. `monitoreo/origen.py`: cambia el import por los modelos reales.
3. `alertas/models.py`: cambia `INSPECCION_MODELO` por `"inspecciones.Inspeccion"`.
4. Ajusta nombres de campos solo en estos archivos, buscando el comentario `CAMPOS DE INSPECCION`:
   `monitoreo/selectores.py`, `monitoreo/presentacion.py`, `alertas/servicios.py` (`evaluar`) y `tests/datos_monitoreo.py`.
5. Quita `provisorio` de `INSTALLED_APPS`, borra la carpeta `provisorio/` y la migración `alertas/migrations/0001_initial.py`.
6. Regenera: `python manage.py makemigrations alertas` y luego `python manage.py migrate`. En tu base local tendrás que revertir antes: `python manage.py migrate alertas zero`.
7. `python -m pytest` y revisa que todo pase.

## 5. Contratos con los otros módulos

**Con Tomás (ingesta, `AlertaService`).** Al recibir una inspección debe:
```python
from alertas.servicios import AlertaService

umbral = AlertaService.obtener_umbral()            # Decimal, en grados
# ... crear la inspección con estado, limite_min_aplicado, limite_max_aplicado
#     y umbral_aplicado = umbral
AlertaService.evaluar(inspeccion)                  # crea la alerta si corresponde (idempotente)
```
Nombres que esperan mis servicios en `Inspeccion`: `estado` (`APROBADO` / `RECHAZADO` / `SIN_RECETA`), `angulo`, `capturada_en`, `batch`, `receta`, `limite_min_aplicado`, `limite_max_aplicado`, `umbral_aplicado`.

**Con Gustavo (auditoría).** `AlertaService.actualizar_umbral()` tiene un `_registrar_auditoria()` vacío en `alertas/servicios.py`. Cuando exista `registrar_auditoria()`, se llama desde ahí. Mientras tanto, `parametro_sistema` guarda quién y cuándo hizo el último cambio.

**Control de acceso.** Usé un decorador propio, `alertas/permisos.py::rol_requerido`. Si el módulo 1 de Gustavo trae el suyo, se reemplaza ese archivo.

## 6. Decisiones que conviene confirmar con el equipo

1. **Umbral en grados, no en porcentaje.** HU10 habla de "5% a 8%", pero el DER de la ES2 guarda `umbral_aplicado` en grados y el mockup también. Implementé grados (por defecto 2°, entre 0 y 10). Hay que corregir la HU10 o cambiar el criterio.
2. **Tres roles.** El umbral lo configuran Supervisor y Administrador (HU10 / RF-19). El mockup tenía cinco roles.
3. **Turnos.** No hay tabla de turnos en la ES2. Supuse 3 turnos de 8 h (06–14, 14–22, 22–06) en `monitoreo/turnos.py`. Es un supuesto académico y debe marcarse así en el informe.
4. **El operador solo ve su turno**, tanto en historial como en alertas (la matriz RBAC de la ES2 solo lo dice para el historial). Se aplicó a alertas para evitar enlaces a registros que no puede abrir.
5. **"Lote activo"** = lote con estado abierto. Con varios lotes abiertos se muestra el resultado más reciente de todos, o el del lote elegido en el selector.
6. **Alerta cercana** solo aplica a resultados aprobados con límites; las inspecciones Sin Receta nunca generan alerta.

## 7. Pendientes que no están en esta entrega

- HU04: registrar la alerta en la bitácora de eventos del batch (depende del módulo 3 de Gustavo).
- Módulos 8 (dashboard y trazabilidad) y 9 (exportación).
- Pruebas manuales CP-31 a 33 (legibilidad, daltonismo, responsive).
- La plantilla no se probó en navegador real: revisa visualmente las 4 pantallas antes de la demo.
