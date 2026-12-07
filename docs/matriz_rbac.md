# Matriz de permisos (RBAC)

Quién puede usar cada parte del sistema. Completa la matriz de ES2 §6.2 (que no tenía columna Supervisor, D-04) con las pantallas que se agregaron en ES3. El control se hace **en el servidor**, en cada ruta, con `@rol_requerido` (RF-04, RNF-03): ocultar un enlace del menú no protege nada.

`tests/test_matriz_rbac.py` recorre **todas** las rutas del proyecto con cada rol y comprueba esta tabla. Si se agrega una ruta y no se anota en su `MATRIZ`, la prueba falla.

| Operación | Rutas | Operador | Supervisor | Administrador | Sistema de captura |
|---|---|---|---|---|---|
| Salud de la aplicación (Health check de Azure) | `salud` | Pública: sin sesión, sin datos | Pública | Pública | Pública |
| Iniciar sesión / recuperar contraseña (CU-01, CU-02) | `login`, `logout`, `recuperar`, `recuperacion_enviada`, `restablecer` | Sí | Sí | Sí | No (usa token) |
| Inicio y cambiar mi contraseña | `inicio`, `cambiar_mi_contrasena` | Sí | Sí | Sí | No |
| Ver resultado en curso (CU-03) | `monitoreo:en_curso`, `monitoreo:ultimo_json` | Sí | Sí | Sí | No |
| Ver histórico (CU-05) | `monitoreo:historial`, `monitoreo:detalle` | Sí (solo lo de su turno en curso, D-16) | Sí (completo) | Sí (completo) | No |
| Ver y visualizar alertas (CU-04) | `alertas:lista`, `alertas:visualizar` | Sí (solo las de su turno en curso, D-16) | Sí | Sí | No |
| Tomar y entregar su turno (CU-16) | `produccion:tomar_turno`, `produccion:entregar_turno` | Sí (solo el propio) | Cierra turnos olvidados | Cierra turnos olvidados | No |
| Asignar, revisar y registrar turnos pasados (CU-17) | `produccion:asignar_turno`, `produccion:turnos`, `produccion:turno_retroactivo` | No | Sí | Sí | No |
| Ver trazabilidad de lote (CU-08) | `reportes:trazabilidad`, `reportes:trazabilidad_lote` | **No (D-17)** | Sí | Sí | No |
| Dashboard de indicadores y comparaciones (CU-06, CU-07, CU-18) | `reportes:indicadores`, `reportes:comparar`, `reportes:comparar_operadores` | No | Sí | Sí | No |
| Mis indicadores del turno y del mes (HU16) | `reportes:mis_indicadores` | Sí (solo los propios) | No | No | No |
| Exportar reportes (CU-09) | `reportes:exportar_csv`, `reportes:exportar_pdf`, `reportes:exportar_operadores_csv` | No | Sí | Sí | No |
| Configurar umbral de alerta (CU-12) | `alertas:umbral` | No | Sí | Sí | No |
| Gestionar usuarios (CU-11) | `lista_usuarios`, `crear_usuario`, `editar_usuario`, `cambiar_estado_usuario`, `asignar_contrasena`, `politica_acceso`, `politica_usuario` | No | No | Sí | No |
| Gestionar recetas (CU-10) | `recetas:*` | No | No | Sí | No |
| Gestionar lotes y batches (CU-14) | `produccion:lista`, `crear`, `detalle`, `cerrar`, `eliminar` | No | No | Sí | No |
| Consultar auditoría (RF-20) | `auditoria:lista` | No | No | Sí | No |
| Registrar inspección vía API (CU-13) | `api:ingesta` | No | No | No | Sí (token) |
| Modificar o borrar auditoría | — (no existe ninguna ruta; `auditoria:lista` solo acepta GET) | No | No | No | No |

**Tomar y entregar turno.** La ruta deja pasar a los tres roles, porque Supervisor y Administrador cierran turnos olvidados (CU-17). Quién puede hacer qué lo decide el servicio `produccion/asignaciones.py`: solo un Operador toma un turno, y solo el dueño o la supervisión lo entrega. Esas reglas se prueban en `tests/test_turnos_operador.py`.

## D-17: la trazabilidad es de Supervisor y Administrador

| | |
|---|---|
| **Contradicción** | ES2 §6.2 y la Hoja de ruta dicen «Operador: Sí (solo lectura)». ES1 asigna la trazabilidad (RF-15, HU07) a «Supervisor / Área de Calidad», y el código desde M9 la protegía con `SUPERVISION`. |
| **Decisión** | Se mantiene solo para Supervisor y Administrador. Se corrige la fila de la matriz. |
| **Por qué** | 1) ES1 es la fuente de los requisitos: RF-15 y HU07 nombran solo a Supervisor y Área de Calidad. 2) La línea de tiempo muestra todas las inspecciones del lote y los operadores de cada turno; abrirla al Operador contradice D-16 y RF-23 (el Operador ve solo lo propio). 3) Lo que el Operador necesita de su lote ya lo tiene en «Monitoreo en curso» y en su historial. |
| **Declarar en ES3** | Como desviación respecto a ES2 §6.2. |
