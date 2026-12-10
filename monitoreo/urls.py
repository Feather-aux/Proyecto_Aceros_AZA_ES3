from django.urls import path

from . import views

app_name = "monitoreo"

urlpatterns = [
    path("", views.en_curso, name="en_curso"),
    path("ultimo/", views.ultimo_json, name="ultimo_json"),
    path("historial/", views.historial, name="historial"),
    path("historial/<int:pk>/", views.detalle, name="detalle"),
    path("captura/<int:pk>/", views.captura, name="captura"),  # Robotic Systems: foto de la captura
]
