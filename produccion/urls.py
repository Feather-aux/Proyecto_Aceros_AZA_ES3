"""Rutas de la gestión de lotes (CU-14) y de los turnos de operador (SC-01).

Se usan con el prefijo: {% url 'produccion:lista' %}, {% url 'produccion:turnos' %}.
"""

from django.urls import path

from . import views, views_turnos

app_name = "produccion"

urlpatterns = [
    path("", views.lista, name="lista"),
    path("nuevo/", views.crear, name="crear"),
    path("<int:pk>/", views.detalle, name="detalle"),
    path("<int:pk>/cerrar/", views.cerrar, name="cerrar"),
    path("<int:pk>/eliminar/", views.eliminar, name="eliminar"),
    # Turnos de operador (SC-01)
    path("turnos/", views_turnos.lista, name="turnos"),
    path("turnos/retroactivo/", views_turnos.retroactivo, name="turno_retroactivo"),
    path("turnos/<int:pk>/entregar/", views_turnos.entregar, name="entregar_turno"),
    path("<int:pk>/tomar/", views_turnos.tomar, name="tomar_turno"),
    path("<int:pk>/asignar/", views_turnos.asignar, name="asignar_turno"),
]
