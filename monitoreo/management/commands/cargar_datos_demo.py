"""Carga datos de demostración para probar monitoreo, historial y alertas.

    python manage.py cargar_datos_demo
    python manage.py cargar_datos_demo --borrar
    python manage.py cargar_datos_demo --clave-usuarios-demo "UnaClaveLarga123"

Solo para desarrollo. Los datos son sintéticos (supuesto académico, no de Aceros AZA).
Todo lo que crea lleva el prefijo DEMO-, y --borrar elimina solo eso: nunca toca datos reales.
"""

import random
from datetime import timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from alertas.models import Alerta
from alertas.servicios import AlertaService
from inspecciones.models import EstadoInspeccion, Inspeccion
from inspecciones.servicios_ingesta import calcular_estado
from produccion.models import Batch, EstadoLote, Lote
from recetas.models import Receta
from usuarios.models import Rol, Usuario

TOTAL = 60  # inspecciones; una cada 8 minutos hacia atrás (≈ 8 horas)
PREFIJO = "DEMO-"


class Command(BaseCommand):
    help = "Carga recetas, lotes, batches e inspecciones de demostración (con prefijo DEMO-)."

    def add_arguments(self, parser):
        parser.add_argument("--borrar", action="store_true", help="Borra antes los datos de demostración.")
        parser.add_argument(
            "--clave-usuarios-demo",
            help="Si se indica, crea operador.demo@aza.cl y supervisor.demo@aza.cl con esa clave.",
        )

    @transaction.atomic
    def handle(self, *args, **opciones):
        demo = Inspeccion.objects.filter(batch__lote__codigo__startswith=PREFIJO)
        if opciones["borrar"]:
            # RN-07: las alertas no se borran; esta vía especial existe solo para los datos DEMO-.
            Alerta.objects.filter(inspeccion__in=demo).borrar_datos_de_demostracion()
            demo.delete()
            Batch.objects.filter(lote__codigo__startswith=PREFIJO).delete()
            Lote.objects.filter(codigo__startswith=PREFIJO).delete()
            Receta.objects.filter(codigo__startswith=PREFIJO).delete()
        elif demo.exists():
            raise CommandError("Ya hay datos de demostración. Usa --borrar para recargarlos.")

        r6 = Receta.objects.create(codigo=f"{PREFIJO}R-06", espesor_mm=6, materialidad="SAE 1008",
                                   limite_min=170, limite_max=190)
        r8 = Receta.objects.create(codigo=f"{PREFIJO}R-08", espesor_mm=8, materialidad="SAE 1010",
                                   limite_min=160, limite_max=185)
        cerrado = EstadoLote.objects.get(nombre=EstadoLote.CERRADO)
        ahora = timezone.now()
        lotes = [
            Lote.objects.create(codigo=f"{PREFIJO}L-001", receta=r6),
            Lote.objects.create(codigo=f"{PREFIJO}L-002", receta=r8),
            Lote.objects.create(codigo=f"{PREFIJO}L-003", receta=r6, estado=cerrado,
                                fecha_inicio=ahora - timedelta(hours=10), fecha_cierre=ahora - timedelta(hours=6)),
        ]
        batches = [Batch.objects.create(lote=lote, codigo_externo=f"B-{n:03d}", timestamp_gatillo=ahora)
                   for n, lote in enumerate(lotes, start=1)]

        estados = {e.nombre: e for e in EstadoInspeccion.objects.all()}
        azar = random.Random(7)
        umbral = AlertaService.obtener_umbral()
        for i in range(TOTAL):
            lote = lotes[2] if i < 10 else lotes[i % 2]
            batch = batches[lotes.index(lote)]
            receta = lote.receta
            centro = (float(receta.limite_min) + float(receta.limite_max)) / 2
            angulo = Decimal(str(round(azar.gauss(centro, 8), 2)))
            if i % 17 == 16:  # cada tanto, una inspección sin receta habilitada (RN-04)
                receta_aplicada, lmin, lmax = None, None, None
            else:
                receta_aplicada, lmin, lmax = receta, receta.limite_min, receta.limite_max
            inspeccion = Inspeccion.objects.create(
                batch=batch, id_externo=f"CAP-{i + 1:04d}", receta=receta_aplicada,
                angulo_grados=angulo, estado=estados[calcular_estado(angulo, lmin, lmax)],
                capturada_en=ahora - timedelta(minutes=8 * (TOTAL - i)),
                limite_min_aplicado=lmin, limite_max_aplicado=lmax, umbral_aplicado=umbral,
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

        alertas = Alerta.objects.filter(inspeccion__in=demo).count()
        self.stdout.write(self.style.SUCCESS(
            f"Listo: {demo.count()} inspecciones y {alertas} alertas de demostración."
        ))
