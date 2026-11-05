from django.urls import path

from . import views

urlpatterns = [
    path("", views.inicio, name="inicio"),
    path("accounts/login/", views.iniciar_sesion, name="login"),
    path("accounts/logout/", views.cerrar_sesion, name="logout"),
]