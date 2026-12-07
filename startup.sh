#!/bin/bash
# Arranque en Azure App Service (módulo final M12). Configurado como «Comando de inicio»: bash startup.sh
# 1. Aplica las migraciones pendientes (si no hay, no hace nada). Si fallan, la aplicación no arranca:
#    es mejor que servir con una base desactualizada.
# 2. Inicia Gunicorn, el servidor de producción. App Service entrega el puerto en PORT.
set -e
python manage.py migrate --noinput
exec gunicorn aceros_aza.wsgi --bind "0.0.0.0:${PORT:-8000}" --workers "${GUNICORN_WORKERS:-2}" \
     --timeout 120 --access-logfile - --error-logfile -
