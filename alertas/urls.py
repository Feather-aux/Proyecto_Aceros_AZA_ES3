from django.urls import path

from . import views

app_name = "alertas"

urlpatterns = [
    path("", views.lista, name="lista"),
    path("<int:pk>/visualizar/", views.visualizar, name="visualizar"),
    path("umbral/", views.umbral, name="umbral"),
]
