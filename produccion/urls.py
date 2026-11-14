"""Rutas de la gestión de lotes (CU-14). Se usan con el prefijo: {% url 'produccion:lista' %}."""

from django.urls import path

from . import views

app_name = "produccion"

urlpatterns = [
    path("", views.lista, name="lista"),
    path("nuevo/", views.crear, name="crear"),
    path("<int:pk>/", views.detalle, name="detalle"),
    path("<int:pk>/cerrar/", views.cerrar, name="cerrar"),
    path("<int:pk>/eliminar/", views.eliminar, name="eliminar"),
]
