"""Carga datos de demostración para probar monitoreo, historial y alertas.

    python manage.py cargar_datos_demo
    python manage.py cargar_datos_demo --borrar
    python manage.py cargar_datos_demo --clave-usuarios-demo "UnaClaveLarga123"

Solo para desarrollo. Los datos son sintéticos (supuesto académico, no de Aceros AZA).
"""

import random
from datetime import timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from alertas.models import Alerta
from alertas.servicios import AlertaService
from inspecciones.models import EstadoInspeccion
from inspecciones.servicios_ingesta import calcular_estado
from provisorio.models import Batch, Inspeccion, Lote, Receta
from usuarios.models import Rol, Usuario

TOTAL = 60  # inspecciones; una cada 8 minutos hacia atrás (≈ 8 horas)


class Command(BaseCommand):
    help = "Carga recetas, lotes, batches e inspecciones de demostración."

    def add_arguments(self, parser):
        parser.add_argument("--borrar", action="store_true", help="Borra antes los datos provisorios.")
        parser.add_argument(
            "--clave-usuarios-demo",
            help="Si se indica, crea operador.demo@aza.cl y supervisor.demo@aza.cl con esa clave.",
        )

    @transaction.atomic
    def handle(self, *args, **opciones):
        if opciones["borrar"]:
            Alerta.objects.all().delete()  # QuerySet.delete: solo para datos de demo
            for modelo in (Inspeccion, Batch, Lote, Receta):
                modelo.objects.all().delete()
        elif Inspeccion.objects.exists():
            raise CommandError("Ya hay datos. Usa --borrar para recargarlos.")

        r6 = Receta.objects.create(codigo="R-06", nombre="Alambrón 6 mm", limite_min=170, limite_max=190)
        r8 = Receta.objects.create(codigo="R-08", nombre="Alambrón 8 mm", limite_min=160, limite_max=185)
        lotes = [
            Lote.objects.create(codigo="L-001", receta=r6),
            Lote.objects.create(codigo="L-002", receta=r8),
            Lote.objects.create(codigo="L-003", receta=r6, estado=Lote.Estado.CERRADO),
        ]
        batches = [Batch.objects.create(lote=l, codigo_externo=f"B-{n:03d}")
                   for n, l in enumerate(lotes, start=1)]

        estados = {e.nombre: e for e in EstadoInspeccion.objects.all()}
        azar = random.Random(7)
        umbral = AlertaService.obtener_umbral()
        ahora = timezone.now()
        for i in range(TOTAL):
            lote = lotes[2] if i < 10 else lotes[i % 2]
            batch = batches[lotes.index(lote)]
            receta = lote.receta
            angulo = Decimal(str(round(azar.gauss((float(receta.limite_min) + float(receta.limite_max)) / 2, 8), 2)))
            if i % 17 == 16:  # cada tanto, una inspección sin receta habilitada
                receta_aplicada, lmin, lmax, umb = None, None, None, None
            else:
                receta_aplicada, lmin, lmax, umb = receta, receta.limite_min, receta.limite_max, umbral
            estado = estados[calcular_estado(angulo, lmin, lmax)]
            inspeccion = Inspeccion.objects.create(
                batch=batch, id_externo=f"CAP-{i + 1:04d}", receta=receta_aplicada,
                angulo=angulo, estado=estado,
                capturada_en=ahora - timedelta(minutes=8 * (TOTAL - i)),
                limite_min_aplicado=lmin, limite_max_aplicado=lmax, umbral_aplicado=umb,
            )
            AlertaService.evaluar(inspeccion)

        if opciones["clave_usuarios_demo"]:
            for correo, nombre, rol in (
                ("operador.demo@aza.cl", "Operador Demo", Rol.OPERADOR),
                ("supervisor.demo@aza.cl", "Supervisor Demo", Rol.SUPERVISOR),
            ):
                if not Usuario.objects.filter(email=correo).exists():
                    Usuario.objects.create_user(
                        correo, opciones["clave_usuarios_demo"], nombre_completo=nombre,
                        rol=Rol.objects.get(nombre=rol),
                    )

        self.stdout.write(self.style.SUCCESS(
            f"Listo: {Inspeccion.objects.count()} inspecciones y {Alerta.objects.count()} alertas."
        ))
