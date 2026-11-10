from django.urls import path

from . import views

urlpatterns = [
    path("", views.inicio, name="inicio"),
    path("accounts/login/", views.iniciar_sesion, name="login"),
    path("accounts/logout/", views.cerrar_sesion, name="logout"),
    # Recuperación de contraseña (CU-02). "enviado/" va ANTES que "<str:token>/":
    # Django prueba las rutas en orden y "enviado" también calzaría como token.
    path("accounts/recuperar/", views.solicitar_recuperacion, name="recuperar"),
    path("accounts/recuperar/enviado/", views.recuperacion_enviada, name="recuperacion_enviada"),
    path("accounts/recuperar/<str:token>/", views.restablecer_contrasena, name="restablecer"),
]