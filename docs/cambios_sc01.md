# Cambios SC-01: operador a cargo, desempeño por operador, contraseñas y confirmaciones

Rama: `feat/sc01-operadores-contrasenas-confirmaciones` · 16-nov-2026
Documento de diseño: `claude/SC01_operadores_desempeno.md` (proyecto). Este archivo resume lo que se implementó y
en qué se aparta del diseño.

## 1. Qué cambió

| Pedido | Implementación | Dónde |
|---|---|---|
| Saber qué operador estuvo a cargo de cada operación y a qué hora | Turnos de operador por **lote** (`AsignacionTurno`): inicio, término, motivo y quién los registró. Cada inspección guarda el turno y el operador vigentes **al capturarse** | `produccion/asignaciones.py`, `inspecciones/servicios_ingesta.py` |
| Tasas de aprobación por operador | Sección «Por operador» en Indicadores: conteos, tasa, rango probable (Wilson 95 %), tasa esperada según sus recetas, diferencia, muestra mínima (30) y mediana de respuesta a alertas | `inspecciones/consultas.py` (`IndicadorService.por_operador`) |
| Comparar operadores | Pantalla «Comparar operadores» (2 a 8), con gráfico y tabla | `/reportes/comparar-operadores/` |
| Extraer datos para gerencia | CSV de indicadores por operador; el CSV/PDF del historial agrega la columna «Operador a cargo» y el filtro por operador | `/reportes/operadores/exportar/csv/` |
| Sin roles nuevos | Solo Operador, Supervisor y Administrador. Indicadores, comparación y exportación: Supervisor y Administrador | `usuarios/permisos.py` (sin cambios) |
| El Administrador asigna la contraseña al crear la cuenta | El formulario pide contraseña y repetición, validadas con la política de ES2 §6.1 **contra la cuenta nueva** (nombre y correo). Ya no se envía el enlace de bienvenida | `usuarios/forms.py`, `usuarios/gestion.py` |
| El Administrador cambia contraseñas directamente | «Cambiar contraseña» en el listado de usuarios, para cualquier rol. Cierra las sesiones abiertas de esa persona, anula sus enlaces de recuperación y levanta el bloqueo por intentos | `/usuarios/<id>/contrasena/` |
| Confirmación al modificar o eliminar | Diálogo único (`<dialog>` en `base.html` + `static/js/confirmar.js`) para todo formulario con `data-confirmar`: editar y desactivar usuarios, cambiar contraseña, editar y deshabilitar recetas, cerrar y eliminar lotes, umbral de alerta, tomar/entregar/asignar/cerrar turnos y turno retroactivo. Tras cada acción se muestra el mensaje de éxito que ya existía | plantillas |

## 2. Reglas nuevas

| ID | Regla | Dónde se hace cumplir |
|---|---|---|
| RN-09 | Dos turnos del mismo lote no se cruzan en el tiempo. Borde `[inicio, fin)`: en el instante del relevo responde quien entra. **Un operador no está a cargo de dos lotes a la vez** (D-15) | `EXCLUDE` en PostgreSQL (`ex_asignacion_lote_sin_solape` y `ex_asignacion_operador_sin_solape`) + servicio y formulario |
| RN-10 | La atribución se calcula en la ingesta por la **hora de captura** y se guarda (copia). Cerrar o corregir un turno no reatribuye; el turno retroactivo solo completa inspecciones **sin** operador | `servicios_ingesta.registrar_inspeccion`, `inspecciones/atribucion.py` |
| RN-11 | Tasa = aprobadas / (aprobadas + rechazadas). Con menos de 30 resultados evaluados se marca «muestra insuficiente» | `inspecciones/consultas.py` |
| RN-12 | Solo un usuario activo con rol Operador queda a cargo. El operador inicia y entrega su propio turno; Supervisor y Administrador pueden asignar, relevar y cerrar | `produccion/asignaciones.py` |

Además: al abrir un lote con «Operador a cargo» se abre su turno; al cerrar el lote se cierra el turno en curso.
Cada inicio, relevo, cierre y turno retroactivo queda en la bitácora del lote y en la auditoría.
Las exportaciones quedan en la auditoría con la nueva acción **Exportación** (además del log del servidor).

## 3. Desviaciones respecto del documento SC-01

| SC-01 proponía | Se implementó | Motivo |
|---|---|---|
| Rol nuevo Gerencia (D-10) | Sin rol nuevo | Decisión del equipo: se mantienen los tres roles |
| Turno por **línea**, con catálogo `linea` y token por línea (D-12) | Turno por **lote** | El código no tiene línea, y el lote ya tenía «operador a cargo». Agregar línea cambiaría la API de ingesta y los tokens; queda como mejora futura |
| Indicadores visibles para el propio operador (D-11) | Solo su resumen del turno en curso (inspecciones y tasa) en «Monitoreo en curso» | Alcance; el panel completo es de supervisión |
| Auditar cada comparación consultada (RNF-14) | Se auditan las **exportaciones**, no las consultas en pantalla | Evitar llenar la bitácora con lecturas |

**D-15 (revisión de SC-01, hallazgo 3).** Al pasar el turno de línea a lote (D-12), la segunda mitad de RN-09
(«un operador no puede estar a cargo de dos líneas al mismo tiempo», CP-42) se había perdido. Se restituye para lotes:
ES1 HU04 pide que el operador reaccione a tiempo ante las alertas de su línea, y RF-15 y HU13 suponen un responsable
identificable en cada momento. El operador debe entregar su turno antes de tomar otro lote.

**D-16 (revisión de SC-01, hallazgo 4).** Historial, detalle y alertas filtraban al Operador por el horario de planta
(06-14, 14-22, 22-06), no por su turno real. Con SC-01 el turno de cada operador existe (`AsignacionTurno`), así que
ES2 §6.2 («Ver histórico — Operador: Sí (su turno)»), HU05 («mi turno de trabajo activo») y RF-23 se cumplen
mostrando al Operador solo las inspecciones atribuidas a su turno en curso, y sus alertas; sin turno en curso no ve
inspecciones. Supervisor y Administrador ven todo. «Monitoreo en curso» abre por defecto el lote del turno del
Operador y oculta «Ver detalle» cuando la inspección no es suya. Regla única: `monitoreo/turnos.py::solo_lo_propio`.

## 4. Base de datos

Migraciones nuevas: `produccion 0003`, `0004` y `0005`, `inspecciones 0006`, `auditoria 0005`, `usuarios 0003`.

`produccion 0003` crea la extensión **btree_gist** (la necesita la restricción EXCLUDE). Es una extensión «trusted»
desde PostgreSQL 13: la puede crear el dueño de la base sin ser superusuario. **En Azure Database for PostgreSQL
(servidor flexible) hay que permitirla antes de migrar**: agregar `BTREE_GIST` al parámetro del servidor
`azure.extensions` (verificar en la documentación de Azure al desplegar).

Las inspecciones registradas antes de esta rama quedan «Sin operador asignado». Si se sabe quién estaba a cargo, un
Supervisor puede registrar el turno con «Registrar turno pasado».

## 5. Pruebas

Archivos nuevos: `test_turnos_operador.py`, `test_turnos_vistas.py`, `test_operador_a_cargo_vistas.py`,
`test_indicadores_operador.py`, `test_confirmaciones.py`, `test_operador_un_lote.py` (D-15),
`test_operador_lo_propio.py` (D-16). Se actualizaron `test_usuarios_gestion.py` (nuevo flujo de
contraseñas) y las pruebas de producción, auditoría y datos de demostración que cuentan eventos o catálogos.

El diálogo de confirmación se probó además en un navegador real (cancelar no envía; confirmar sí).
`python manage.py generar_datos_demo --borrar` carga tres operadores de demostración (sin contraseña utilizable) y
cuatro turnos, para ver las pantallas nuevas con datos.
