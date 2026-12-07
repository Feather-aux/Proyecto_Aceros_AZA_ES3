"""Deja lista la base para las pruebas de carga con Locust (observaciones 4 y 14 del docente).

Uso (la contraseña de las cuentas de carga se lee de la variable CARGA_CLAVE, nunca de la línea de comandos):

    $env:CARGA_CLAVE = "<clave larga>"          # PowerShell
    python manage.py preparar_carga

Crea, si no existen, todo con el prefijo CARGA-: una receta, dos lotes abiertos (uno para el tráfico de las
cámaras y otro para el «vigía» que mide la demora del monitoreo), una cuenta Operador y una Supervisor, y un
token de ingesta nuevo. Al final muestra las variables que necesita carga/locustfile.py.
No borra nada: los datos de carga quedan identificados por su prefijo.
"""

import os
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from inspecciones.servicios_tokens import crear_token
from produccion.models import Lote
from recetas.models import Receta
from usuarios.models import Rol, Usuario

PREFIJO = "CARGA-"
CUENTAS = {Rol.OPERADOR: "carga-operador@aceros-aza.local", Rol.SUPERVISOR: "carga-supervisor@aceros-aza.local"}


class Command(BaseCommand):
    help = "Crea receta, lotes, cuentas y token con prefijo CARGA- para las pruebas de carga (Locust)."

    def handle(self, *args, **opciones):
        clave = os.environ.get("CARGA_CLAVE", "")
        if len(clave) < 12:
            raise CommandError("Define la variable CARGA_CLAVE con una contraseña de al menos 12 caracteres.")

        receta, _ = Receta.objects.get_or_create(
            codigo=f"{PREFIJO}R06",
            defaults={"espesor_mm": Decimal("6.00"), "materialidad": "SAE 1008",
                      "limite_min": Decimal("170"), "limite_max": Decimal("190")},
        )
        lotes = {}
        for nombre in ("CAMARAS", "VIGIA"):
            lotes[nombre], _ = Lote.objects.get_or_create(
                codigo=f"{PREFIJO}{nombre}", defaults={"receta": receta, "fecha_inicio": timezone.now()},
            )
            if not lotes[nombre].abierto:
                raise CommandError(f"El lote {lotes[nombre].codigo} está cerrado y un lote no se reabre: "
                                   "usa otra base o cambia PREFIJO en este comando.")

        for rol, email in CUENTAS.items():
            usuario = Usuario.objects.filter(email=email).first() or Usuario.objects.create_user(
                email, None, nombre_completo=f"Carga {rol}", rol=Rol.objects.get(nombre=rol))
            usuario.set_password(clave)
            usuario.debe_cambiar_contrasena = False  # cuenta técnica: no pasa por el cambio obligatorio
            usuario.save(update_fields=["password", "debe_cambiar_contrasena"])

        _, token = crear_token(f"{PREFIJO}Locust {timezone.localtime():%d-%m-%Y %H:%M}")

        self.stdout.write(self.style.SUCCESS("Listo. Variables para carga/locustfile.py (PowerShell):"))
        self.stdout.write(f'$env:CARGA_TOKEN = "{token}"')
        self.stdout.write(f'$env:CARGA_LOTE = "{lotes["CAMARAS"].codigo}"')
        self.stdout.write(f'$env:CARGA_LOTE_VIGIA = "{lotes["VIGIA"].codigo}"')
        self.stdout.write(f'$env:CARGA_LOTE_VIGIA_ID = "{lotes["VIGIA"].pk}"')
        self.stdout.write(f'$env:CARGA_OPERADOR = "{CUENTAS[Rol.OPERADOR]}"')
        self.stdout.write(f'$env:CARGA_SUPERVISOR = "{CUENTAS[Rol.SUPERVISOR]}"')
        self.stdout.write("La clave de ambas cuentas es la de CARGA_CLAVE. El token se muestra solo esta vez.")
