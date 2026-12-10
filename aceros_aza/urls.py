"""
URL configuration for aceros_aza project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.1/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.urls import include, path

from .acerca import acerca
from .salud import salud

urlpatterns = [
    path("salud/", salud, name="salud"),
    path("acerca/", acerca, name="acerca"),  # Robotic Systems: versión y autoría
    path("", include("usuarios.urls")),
    path("auditoria/", include("auditoria.urls")),
    path("recetas/", include("recetas.urls")),
    path("lotes/", include("produccion.urls")),
    path("monitoreo/", include("monitoreo.urls")),
    path("alertas/", include("alertas.urls")),
    path("api/v1/", include("inspecciones.api.urls")),
    path("reportes/", include("inspecciones.urls")),
]
