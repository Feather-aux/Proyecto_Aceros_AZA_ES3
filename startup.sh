#!/bin/bash
# Arranque en Azure (módulo final M12). Es el comando de la imagen (Dockerfile: CMD bash startup.sh).
# 1. Aplica las migraciones pendientes (si no hay, no hace nada). Si fallan, la aplicación no arranca:
#    es mejor que servir con una base desactualizada.
# 2. Inicia Gunicorn, el servidor de producción, en el puerto PORT (8000 en la imagen).
set -e
python manage.py migrate --noinput
exec gunicorn aceros_aza.wsgi --bind "0.0.0.0:${PORT:-8000}" --workers "${GUNICORN_WORKERS:-2}" \
     --timeout 120 --access-logfile - --error-logfile -
