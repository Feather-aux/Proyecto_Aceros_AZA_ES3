"""Rutas de la API REST versión 1 (ES2 §2.3: contrato JSON bajo /api/v1)."""

from django.urls import path

from .vistas import InspeccionIngestaView

app_name = "api"

urlpatterns = [
    # Sin barra final, tal como lo define el plan: POST /api/v1/inspecciones
    path("inspecciones", InspeccionIngestaView.as_view(), name="ingesta"),
]
