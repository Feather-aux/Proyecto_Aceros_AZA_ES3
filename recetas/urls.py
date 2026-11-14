"""Rutas de la gestión de recetas (CU-10). Se usan con el prefijo: {% url 'recetas:lista' %}."""

from django.urls import path

from . import views

app_name = "recetas"

urlpatterns = [
    path("", views.lista, name="lista"),
    path("nueva/", views.crear, name="crear"),
    path("<int:pk>/editar/", views.editar, name="editar"),
    path("<int:pk>/estado/", views.cambiar_estado, name="estado"),
]
