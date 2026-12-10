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

# Protección por conexión (Robotic Systems, 9-12-2026): intentos fallidos desde una misma IP en una ventana
# de tiempo, sin importar la cuenta. Desde «captcha_tras» fallos se pide un CAPTCHA; en «max_intentos_ip»
# la IP queda frenada hasta que pase la ventana.
IP_INTENTOS_MIN, IP_INTENTOS_MAX = 5, 200
VENTANA_MIN, VENTANA_MAX = 1, 1440
CAPTCHA_MIN, CAPTCHA_MAX = 1, 50
