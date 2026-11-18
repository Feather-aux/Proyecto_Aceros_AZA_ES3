"""Carga datos de demostración pasando por las reglas reales del sistema (módulo 7 · K-9).

Uso:
    python manage.py generar_datos_demo
    python manage.py generar_datos_demo --horas 12 --intervalo 3
    python manage.py generar_datos_demo --borrar          (borra los DEMOSIM- y vuelve a cargar)
    python manage.py generar_datos_demo --solo-borrar

Solo para desarrollo. Todo lo que crea lleva el prefijo DEMOSIM- y el borrado elimina solo
eso. La auditoría registra al administrador indicado con --usuario (o al primero activo).
El detalle del escenario está en inspecciones/datos_demo.py.
"""

from django.core.management.base import BaseCommand, CommandError

from inspecciones import datos_demo
from usuarios.models import EstadoUsuario, Rol, Usuario


class Command(BaseCommand):
    help = "Carga recetas, lotes e inspecciones de demostración (prefijo DEMOSIM-) usando los servicios reales."

    def add_arguments(self, parser):
        parser.add_argument("--horas", type=float, default=8, help="Periodo simulado hacia atrás (por defecto: 8).")
        parser.add_argument("--intervalo", type=float, default=5,
                            help="Minutos entre inspecciones de un mismo lote (por defecto: 5).")
        parser.add_argument("--semilla", type=int, default=7, help="Semilla del generador (por defecto: 7).")
        parser.add_argument("--rechazo", type=float, default=0.08, help="Proporción de rechazos (por defecto: 0.08).")
        parser.add_argument("--cercano", type=float, default=0.12,
                            help="Proporción de aprobados cerca del límite (por defecto: 0.12).")
        parser.add_argument("--usuario", help="Correo del Administrador que queda en la auditoría.")
        parser.add_argument("--borrar", action="store_true", help="Borra antes los datos DEMOSIM- y vuelve a cargar.")
        parser.add_argument("--solo-borrar", action="store_true", help="Borra los datos DEMOSIM- y no carga nada.")

    def handle(self, *args, **opciones):
        if opciones["borrar"] or opciones["solo_borrar"]:
            datos_demo.borrar()
            self.stdout.write("Datos DEMOSIM- eliminados (la auditoría los conserva).")
            if opciones["solo_borrar"]:
                return

        por = self._administrador(opciones["usuario"])
        try:
            resumen = datos_demo.generar(
                por, horas=opciones["horas"], intervalo_minutos=opciones["intervalo"], semilla=opciones["semilla"],
                proporcion_rechazo=opciones["rechazo"], proporcion_cercano=opciones["cercano"],
            )
        except (datos_demo.DatosDemoExistentes, ValueError) as error:
            raise CommandError(str(error)) from None

        estados = ", ".join(f"{nombre}: {cantidad}" for nombre, cantidad in sorted(resumen.por_estado.items()))
        self.stdout.write(self.style.SUCCESS(
            f"Listo: {resumen.recetas} recetas, {resumen.lotes} lotes, {resumen.inspecciones} inspecciones "
            f"({estados}) y {resumen.alertas} alertas; {resumen.operadores} operadores y {resumen.turnos} turnos. "
            f"Auditoría a nombre de {por.email}."
        ))

    @staticmethod
    def _administrador(correo):
        administradores = Usuario.objects.filter(rol__nombre=Rol.ADMINISTRADOR, estado__nombre=EstadoUsuario.ACTIVO)
        if correo:
            por = administradores.filter(email=correo.strip().lower()).first()
            if por is None:
                raise CommandError(f"No hay un Administrador activo con el correo {correo}.")
            return por
        por = administradores.order_by("id").first()
        if por is None:
            raise CommandError("Se necesita un Administrador activo para registrar la auditoría.")
        return por
