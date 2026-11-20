"""Datos de demostración que pasan por las reglas reales del sistema (módulo 7, contrato K-9).

Lo usa el comando `python manage.py generar_datos_demo`. A diferencia de cargar datos
directamente en las tablas, aquí cada pieza se crea con el servicio que la crea en producción:

    recetas      recetas.gestion.crear_receta() / cambiar_estado()   (Gustavo: auditoría)
    lotes        produccion.gestion.crear_lote() / cerrar_lote()      (Gustavo: eventos y auditoría)
    turnos       produccion.asignaciones.iniciar_turno()               (SC-01: operador a cargo y relevos)
    resultados   simulador.generador.Generador                         (paso 1 del módulo 7)
    inspecciones inspecciones.servicios_ingesta.registrar_inspeccion() (estado, copia de límites, alertas)

Escenario (SUPUESTO ACADÉMICO, datos sintéticos) a lo largo de las últimas `horas`:

    DEMOSIM-L-001  receta R-06 (170–190°)  abierto toda la primera mitad y después CERRADO
    DEMOSIM-L-002  receta R-08 (160–185°)  abierto en la segunda mitad (sigue abierto)
    DEMOSIM-L-003  receta R-10 (175–195°)  abierto todo el periodo; su receta se DESHABILITA en el
                                            último cuarto, así que sus inspecciones pasan a «Sin receta»

Operadores (SC-01), cuentas DEMOSIM sin contraseña utilizable (no pueden iniciar sesión):
    Ana     a cargo de L-001 desde su apertura hasta su cierre, y de L-002 desde su apertura.
    Benito  toma L-003 media hora después de abrirse (esa media hora queda «Sin operador asignado»).
    Carla   releva a Benito en L-003 a mitad del periodo.
Los turnos los asigna el administrador que ejecuta el comando (queda en la auditoría a su nombre).

Fechas: los servicios trabajan con la hora actual, así que después de cada paso se llevan al
pasado las fechas del dominio (inicio y cierre del lote, eventos de lote y registro de cada
inspección) para que la línea de tiempo sea coherente. La bitácora de auditoría y la fecha de
emisión de las alertas NO se modifican (son inmutables, RF-20 y RN-07): muestran cuándo se
ejecutó el comando, que es la verdad.
"""

from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from alertas.models import Alerta
from produccion.asignaciones import iniciar_turno
from produccion.gestion import cerrar_lote, crear_lote
from produccion.models import AsignacionTurno, Batch, EventoLote, Lote, MotivoCierreTurno, TipoEventoLote, Turno
from recetas.gestion import cambiar_estado, crear_receta
from recetas.models import Receta
from simulador.generador import ConfiguracionGenerador, Generador
from usuarios.models import Rol, Usuario

from .models import Inspeccion
from .servicios_ingesta import registrar_inspeccion

PREFIJO = "DEMOSIM-"  # todo lo que crea generar_datos_demo lleva este prefijo; --borrar elimina solo eso
PREFIJO_CORREO = "demosim-"  # las cuentas de operadores de demostración (el correo se guarda en minúsculas)
OPERADORES = {  # clave: (nombre completo, correo)
    "ana": ("Ana Pérez (demo)", f"{PREFIJO_CORREO}ana@aceros-aza.local"),
    "benito": ("Benito Soto (demo)", f"{PREFIJO_CORREO}benito@aceros-aza.local"),
    "carla": ("Carla Díaz (demo)", f"{PREFIJO_CORREO}carla@aceros-aza.local"),
}
# Los batches de demostración no usan «B-» como el simulador: si coincidieran, al simular sobre un lote
# DEMOSIM- la API respondería 409 y las primeras mediciones del simulador se perderían.
PREFIJO_BATCH = "DEMO-B-"
REGISTRO_DEMORA = timedelta(seconds=2)  # la inspección «llega» al sistema 2 s después de capturarse

RECETAS = [
    # código, espesor, materialidad, mínimo, máximo
    ("R-06", Decimal("6.00"), "SAE 1008", Decimal("170.00"), Decimal("190.00")),
    ("R-08", Decimal("8.00"), "SAE 1010", Decimal("160.00"), Decimal("185.00")),
    ("R-10", Decimal("10.00"), "SAE 1020", Decimal("175.00"), Decimal("195.00")),
]


class DatosDemoExistentes(Exception):
    """Ya hay datos DEMOSIM- y no se pidió borrarlos."""


@dataclass
class ResumenDemo:
    recetas: int = 0
    lotes: int = 0
    operadores: int = 0
    turnos: int = 0
    inspecciones: int = 0
    alertas: int = 0
    por_estado: dict = field(default_factory=dict)


def existen():
    return Lote.objects.filter(codigo__startswith=PREFIJO).exists() or \
        Receta.objects.filter(codigo__startswith=PREFIJO).exists() or \
        Usuario.objects.filter(email__startswith=PREFIJO_CORREO).exists()


def borrar():
    """Elimina SOLO los datos DEMOSIM-. La auditoría no se toca: queda constancia de que existieron."""
    with transaction.atomic():
        inspecciones = Inspeccion.objects.filter(batch__lote__codigo__startswith=PREFIJO)
        # RN-07: las alertas no se borran; esta vía especial existe solo para datos de demostración.
        Alerta.objects.filter(inspeccion__in=inspecciones).borrar_datos_de_demostracion()
        inspecciones.delete()
        AsignacionTurno.objects.filter(lote__codigo__startswith=PREFIJO).delete()
        Batch.objects.filter(lote__codigo__startswith=PREFIJO).delete()
        EventoLote.objects.filter(lote__codigo__startswith=PREFIJO).delete()
        Lote.objects.filter(codigo__startswith=PREFIJO).delete()
        Receta.objects.filter(codigo__startswith=PREFIJO).delete()
        Usuario.objects.filter(email__startswith=PREFIJO_CORREO).delete()


def _llevar_al_pasado_la_apertura(lote, momento):
    Lote.objects.filter(pk=lote.pk).update(fecha_inicio=momento, turno=Turno.de_la_hora(momento))
    lote.eventos.filter(tipo__nombre=TipoEventoLote.APERTURA).update(ocurrido_en=momento)


def _llevar_al_pasado_el_cierre(lote, momento):
    Lote.objects.filter(pk=lote.pk).update(fecha_cierre=momento)
    lote.eventos.filter(tipo__nombre=TipoEventoLote.CIERRE).update(ocurrido_en=momento)
    # El turno que cerró el cierre del lote termina también en ese momento (SC-01).
    lote.asignaciones.filter(motivo_cierre__nombre=MotivoCierreTurno.CIERRE_LOTE).update(fin=momento)
    lote.eventos.filter(tipo__nombre=TipoEventoLote.FIN_TURNO, ocurrido_en__gt=momento).update(ocurrido_en=momento)


def _crear_operadores():
    """Cuentas de operador de demostración, sin contraseña utilizable (no pueden iniciar sesión)."""
    rol = Rol.objects.get(nombre=Rol.OPERADOR)
    return {
        clave: Usuario.objects.create_user(correo, None, nombre_completo=nombre, rol=rol)
        for clave, (nombre, correo) in OPERADORES.items()
    }


def generar(por, horas=8, intervalo_minutos=5, semilla=7, proporcion_rechazo=0.08, proporcion_cercano=0.12,
            ahora=None):
    """Crea el escenario completo y devuelve un ResumenDemo. `por` es el administrador que lo ejecuta."""
    if existen():
        raise DatosDemoExistentes("Ya hay datos de demostración DEMOSIM-. Use --borrar para recargarlos.")
    if horas <= 0 or intervalo_minutos <= 0:
        raise ValueError("Las horas y el intervalo deben ser mayores que 0.")

    ahora = ahora or timezone.now()
    inicio = ahora - timedelta(hours=horas)
    mitad = ahora - timedelta(hours=horas / 2)
    ultimo_cuarto = ahora - timedelta(hours=horas / 4)
    paso = timedelta(minutes=intervalo_minutos)

    with transaction.atomic():
        recetas = {
            codigo: crear_receta(f"{PREFIJO}{codigo}", espesor, material, minimo, maximo, habilitada=True, por=por)
            for codigo, espesor, material, minimo, maximo in RECETAS
        }

        # Cada lote: (receta, desde, hasta, ¿se cierra al final?)
        plan = {
            f"{PREFIJO}L-001": (recetas["R-06"], inicio, mitad, True),
            f"{PREFIJO}L-002": (recetas["R-08"], mitad, ahora, False),
            f"{PREFIJO}L-003": (recetas["R-10"], inicio, ahora, False),
        }

        operadores = _crear_operadores()
        # Turnos (SC-01): (momento, código de lote, operador). Ver el docstring del módulo.
        turnos = [
            (inicio, f"{PREFIJO}L-001", "ana"),
            (inicio + timedelta(minutes=30), f"{PREFIJO}L-003", "benito"),
            (mitad, f"{PREFIJO}L-002", "ana"),
            (mitad, f"{PREFIJO}L-003", "carla"),
        ]

        # Línea de tiempo con todo lo que pasa. En un mismo instante: aperturas, cierres, turnos y mediciones.
        # El cierre va antes que los turnos: a la mitad, Ana entrega L-001 y recién ahí toma L-002 (RN-09).
        sucesos = [(momento, 0.5, "turno", (codigo, clave)) for momento, codigo, clave in turnos]
        for orden, (codigo, (receta, desde, hasta, se_cierra)) in enumerate(plan.items()):
            sucesos.append((desde, 0, "abrir", codigo))
            generador = Generador(ConfiguracionGenerador(
                codigo_lote=codigo, limite_min=receta.limite_min, limite_max=receta.limite_max, inicio=desde,
                intervalo=paso, proporcion_rechazo=proporcion_rechazo, proporcion_cercano=proporcion_cercano,
                prefijo_batch=PREFIJO_BATCH,
            ), semilla=semilla + orden)
            momento = desde + paso / 2  # la primera medición, un poco después de abrir
            while momento < hasta:
                sucesos.append((momento, 1, "medir", generador.siguiente(capturada_en=momento)))
                momento += paso
            if se_cierra:
                sucesos.append((hasta, 0.25, "cerrar", codigo))
        sucesos.append((ultimo_cuarto, 1, "deshabilitar", recetas["R-10"]))
        sucesos.sort(key=lambda suceso: (suceso[0], suceso[1]))

        lotes = {}
        resumen = ResumenDemo(recetas=len(recetas))
        for momento, _prioridad, accion, dato in sucesos:
            if accion == "abrir":
                receta = plan[dato][0]
                lotes[dato] = crear_lote(dato, receta, usuario=None, por=por)
                _llevar_al_pasado_la_apertura(lotes[dato], momento)
            elif accion == "cerrar":
                cerrar_lote(Lote.objects.get(pk=lotes[dato].pk), por=por)
                _llevar_al_pasado_el_cierre(lotes[dato], momento)
            elif accion == "turno":
                codigo, clave = dato
                iniciar_turno(Lote.objects.get(pk=lotes[codigo].pk), operadores[clave], por=por, ahora=momento)
                resumen.turnos += 1
            elif accion == "deshabilitar":
                cambiar_estado(dato, habilitada=False, por=por)
            elif accion == "medir":
                resultado = registrar_inspeccion(
                    codigo_lote=dato["codigoLote"], codigo_batch=dato["codigoBatch"], id_externo=dato["idExterno"],
                    angulo_grados=Decimal(str(dato["anguloGrados"])), capturada_en=momento,
                    estado_origen=dato["estadoOrigen"],
                )  # sin token: D-08 permite dejarlo vacío en datos cargados por comando
                Inspeccion.objects.filter(pk=resultado.inspeccion.pk).update(registrada_en=momento + REGISTRO_DEMORA)
                resumen.inspecciones += 1
                resumen.alertas += len(resultado.alertas)
                nombre = resultado.inspeccion.estado.nombre
                resumen.por_estado[nombre] = resumen.por_estado.get(nombre, 0) + 1

        resumen.lotes = len(lotes)
        resumen.operadores = len(operadores)
    return resumen
