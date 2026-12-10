# Imagen de producción de Aceros AZA (módulo final M12) para Azure Container Apps.
# La suscripción Azure for Students tiene cuota 0 de App Service (F1 y B1) y no admite pedir más,
# así que la aplicación se publica como contenedor (ES2 ya preveía «imagen de aplicación para nube»).
#
#   docker build -t aceros-aza --build-arg COMMIT=$(git rev-parse HEAD) .
#   docker run --env-file .env -p 8000:8000 aceros-aza
FROM python:3.13-slim

# Conecta la imagen con el repositorio en ghcr.io. Sin esta etiqueta, GitHub no le da permiso al token del
# workflow (GITHUB_TOKEN) para crear el paquete y el push termina en «denied».
LABEL org.opencontainers.image.source="https://github.com/Feather-aux/Proyecto_Aceros_AZA_ES3" \
      org.opencontainers.image.description="Aceros AZA: monitoreo y trazabilidad del trefilado"

# Sin archivos .pyc y con la salida sin búfer: los registros llegan al instante al «Log stream».
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PORT=8000

WORKDIR /app

# Primero las dependencias: si solo cambia el código, Docker reutiliza esta capa y la compilación es rápida.
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

# Commit desplegado, que se muestra al pie de cada pantalla junto a la versión (Robotic Systems).
ARG COMMIT=""
RUN echo "$COMMIT" > COMMIT

# Estáticos comprimidos dentro de la imagen (WhiteNoise los entrega). collectstatic no abre la base,
# pero settings.py exige estas variables: se usan valores de relleno que no quedan en la imagen final.
RUN SECRET_KEY=solo-para-compilar DB_NAME=x DB_USER=x DB_PASSWORD=x \
    python manage.py collectstatic --noinput

# La aplicación no corre como root: si alguien la vulnera, no controla el contenedor.
RUN useradd --create-home --uid 1000 aza && chown -R aza:aza /app
USER aza

EXPOSE 8000
CMD ["bash", "startup.sh"]
