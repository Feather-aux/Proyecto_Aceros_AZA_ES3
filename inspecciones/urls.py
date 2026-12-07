"""Rutas de los módulos 11 y 12. Se incluyen en aceros_aza/urls.py como path("reportes/", ...).

El nombre de espacio es «reportes» (y no «inspecciones») para no chocar con las rutas de la API de ingesta.
"""

from django.urls import path

from . import views

app_name = "reportes"

urlpatterns = [
    path("trazabilidad/", views.trazabilidad, name="trazabilidad"),
    path("trazabilidad/<int:pk>/", views.trazabilidad, name="trazabilidad_lote"),
    path("exportar/csv/", views.exportar_csv, name="exportar_csv"),
    path("exportar/pdf/", views.exportar_pdf, name="exportar_pdf"),
    path("indicadores/", views.indicadores, name="indicadores"),
    path("mis-indicadores/", views.mis_indicadores, name="mis_indicadores"),  # HU16: solo Operador
    path("comparar/", views.comparar, name="comparar"),
    # SC-01: indicadores por operador
    path("comparar-operadores/", views.comparar_operadores, name="comparar_operadores"),
    path("operadores/exportar/csv/", views.exportar_operadores_csv, name="exportar_operadores_csv"),
]
