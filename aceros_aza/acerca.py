"""Página «Acerca de» (retroalimentación escrita de Robotic Systems): versión, cliente y equipo.

Es pública, igual que el login: no muestra datos de la planta ni de las personas que la usan.
"""

from django.shortcuts import render

TECNOLOGIAS = [
    ("Django 6.1 y Django REST Framework", "aplicación web y API de ingesta"),
    ("PostgreSQL 17 (Azure Database for PostgreSQL)", "base de datos"),
    ("Azure Container Apps (Docker), Gunicorn y WhiteNoise", "publicación en la nube"),
    ("Bootstrap 5 y Chart.js", "interfaz y gráficos"),
    ("pytest, Playwright y Locust", "pruebas unitarias, de punta a punta y de carga"),
]


def acerca(request):
    plantilla_base = "layout/app.html" if request.user.is_authenticated else "base.html"
    return render(request, "acerca.html", {"plantilla_base": plantilla_base, "tecnologias": TECNOLOGIAS})
