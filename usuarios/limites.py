"""Rangos permitidos de la política de acceso (RNF-01 · retroalimentación de Robotic Systems).

Un solo lugar para los límites: los usan settings.py (variables de entorno), el modelo
(restricciones CHECK de la base) y los formularios del Administrador.
Este archivo no importa nada de Django: settings.py lo lee antes de que Django esté listo.
"""

# Intentos fallidos antes del bloqueo. Menos de 3 bloquea por un simple error de tipeo;
# más de 10 deja demasiado margen a quien prueba contraseñas.
INTENTOS_MIN, INTENTOS_MAX = 3, 10

# Minutos que dura el bloqueo: de 1 minuto a 24 horas.
MINUTOS_MIN, MINUTOS_MAX = 1, 1440

# Minutos de inactividad antes de que la sesión expire: de 5 minutos a 8 horas (un turno).
SESION_MIN, SESION_MAX = 5, 480
