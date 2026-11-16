# Interfaz (diseño del prototipo ES2)

Rama: `feat/interfaz-prototipo-es2`. Cambio solo estético: no modifica vistas, rutas, permisos, formularios ni datos.

## Cómo está armada

| Archivo | Qué hace |
|---|---|
| `static/css/aza.css` | Colores, tipografía y componentes del prototipo (barra lateral, barra superior, acceso público, tarjetas de módulo). Se carga **después** de Bootstrap y le da ese aspecto a las clases que ya usan las plantillas (`.card`, `.btn`, `.table`, `.badge`, `.alert`, `.form-control`), así la mayoría de las pantallas cambió sin tocar su HTML. |
| `templates/base.html` | Carga `aza.css` y `static/js/interfaz.js`. |
| `templates/layout/app.html` | Marco con sesión: barra lateral, barra superior (sección actual, cuenta, cerrar sesión), mensajes y pie. |
| `templates/layout/menu.html` | Barra lateral. Mismos enlaces y mismas condiciones por rol que el menú anterior (la seguridad sigue en el servidor). |
| `templates/layout/publico.html` | Marco del acceso: panel verde a la izquierda y formulario a la derecha. Lo usan login y recuperación. |
| `templates/layout/_icono.html`, `_modulo.html`, `_seccion.html` | Íconos de línea, tarjetas de módulo del inicio y nombre de la sección en la barra superior. |
| `static/js/interfaz.js` | Abre y cierra la barra lateral en pantallas angostas. |

## Equivalencias con el prototipo

| Prototipo | Bootstrap en las plantillas |
|---|---|
| `button` (principal) | `.btn-success`, `.btn-primary` |
| `button.secondary` | `.btn-outline-secondary`, `-primary`, `-success` |
| `button.danger` | `.btn-outline-danger` |
| `.pill green / red / amber / gray` | `.badge.text-bg-success / danger / warning / secondary` |
| `.notice`, `.notice.warning`, `.form-error` | `.alert-secondary`, `.alert-warning`, `.alert-danger` |

Para una pantalla nueva basta usar esas clases de Bootstrap: el aspecto del prototipo se aplica solo.
