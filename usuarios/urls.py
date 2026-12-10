from django.urls import path

from . import captcha, views

urlpatterns = [
    path("", views.inicio, name="inicio"),
    path("accounts/login/", views.iniciar_sesion, name="login"),
    path("accounts/logout/", views.cerrar_sesion, name="logout"),
    path("accounts/cambiar-contrasena/", views.cambiar_mi_contrasena, name="cambiar_mi_contrasena"),  # SC-01
    # Recuperación de contraseña (CU-02). "enviado/" va ANTES que "<str:token>/":
    # Django prueba las rutas en orden y "enviado" también calzaría como token.
    path("accounts/recuperar/", views.solicitar_recuperacion, name="recuperar"),
    path("accounts/recuperar/enviado/", views.recuperacion_enviada, name="recuperacion_enviada"),
    path("accounts/recuperar/<str:token>/", views.restablecer_contrasena, name="restablecer"),
    # Gestión de usuarios (CU-11, solo Administrador). CP-23 prueba /usuarios/ con un Operador.
    path("usuarios/", views.lista_usuarios, name="lista_usuarios"),
    path("usuarios/nuevo/", views.crear_usuario, name="crear_usuario"),
    path("usuarios/<int:pk>/editar/", views.editar_usuario, name="editar_usuario"),
    path("usuarios/<int:pk>/estado/", views.cambiar_estado_usuario, name="cambiar_estado_usuario"),
    path("usuarios/<int:pk>/contrasena/", views.asignar_contrasena, name="asignar_contrasena"),
    # Política de bloqueo por intentos fallidos (RNF-01 · Robotic Systems): global y por cuenta.
    path("usuarios/politica-acceso/", views.politica_acceso, name="politica_acceso"),
    path("usuarios/<int:pk>/acceso/", views.politica_usuario, name="politica_usuario"),
    # Robotic Systems: avisos de seguridad y desbloqueo rápido por el Supervisor.
    path("seguridad/", views.seguridad_acceso, name="seguridad_acceso"),
    path("accounts/captcha.png", captcha.imagen_captcha, name="captcha"),
    path("usuarios/<int:pk>/desbloquear/", views.desbloquear_usuario, name="desbloquear_usuario"),
]
