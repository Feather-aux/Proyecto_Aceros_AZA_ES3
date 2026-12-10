"""Reglas de acceso del módulo usuarios: autenticación y bloqueo por intentos fallidos.

Cubre: CU-01 (flujos alternativos 1 y 2) · RF-01 · RNF-01 · HU01 · CP-02 y CP-03.
Política (ES2 §6.1): N intentos fallidos consecutivos bloquean la cuenta por M minutos.
N y M ya no están fijos en el código (retroalimentación de Robotic Systems): salen de la
excepción propia del usuario o, si no tiene, de la política global (PoliticaAcceso), que el
Administrador edita y que parte con las variables ACCESO_MAX_INTENTOS y ACCESO_MINUTOS_BLOQUEO.

Las vistas no contienen estas reglas: solo llaman a `autenticar()` y muestran el resultado.
"""

import math
from dataclasses import dataclass
from datetime import timedelta

from django.contrib.auth import authenticate
from django.utils import timezone

from auditoria.servicios import ip_de

from .avisos import avisar_bloqueo, avisar_ip_frenada
from .models import EventoAcceso, PoliticaAcceso, Usuario


@dataclass(frozen=True)
class Politica:
    """Los dos valores que se aplican a una cuenta y de dónde salieron (para mostrarlo en pantalla)."""

    max_intentos: int
    minutos_bloqueo: int
    propia: bool = False  # True si al menos uno de los valores es una excepción individual


def politica_de(usuario):
    """Política que se aplica a `usuario`: cada valor propio manda; el que falte sale de la global."""
    general = PoliticaAcceso.vigente()
    max_intentos = usuario.max_intentos_propio
    minutos = usuario.minutos_bloqueo_propio
    return Politica(
        max_intentos=max_intentos if max_intentos is not None else general.max_intentos_fallidos,
        minutos_bloqueo=minutos if minutos is not None else general.minutos_bloqueo,
        propia=max_intentos is not None or minutos is not None,
    )


@dataclass
class ResultadoAcceso:
    """Lo que devuelve `autenticar()`. Hay tres casos posibles:

    - Éxito:                `usuario` tiene valor.
    - Cuenta bloqueada:     `bloqueado=True` y `minutos_restantes` indica la espera.
    - Credenciales malas:   todo en su valor por defecto (mensaje genérico, sin detalles).
    """

    usuario: Usuario | None = None
    bloqueado: bool = False
    minutos_restantes: int = 0

    @property
    def exitoso(self):
        return self.usuario is not None


def esta_bloqueado(usuario, ahora):
    """True si la cuenta tiene un bloqueo vigente en el instante `ahora`."""
    return usuario.bloqueado_hasta is not None and usuario.bloqueado_hasta > ahora


def minutos_restantes(usuario, ahora):
    """Minutos que faltan para el desbloqueo, redondeados hacia arriba (mínimo 1)."""
    segundos = (usuario.bloqueado_hasta - ahora).total_seconds()
    return max(1, math.ceil(segundos / 60))


def fallos_de_ip(ip, politica, ahora=None):
    """Intentos fallidos desde esa IP dentro de la ventana de la política (cualquier cuenta)."""
    if not ip:
        return 0
    desde = (ahora or timezone.now()) - timedelta(minutes=politica.ventana_ip_minutos)
    return EventoAcceso.objects.filter(tipo=EventoAcceso.FALLIDO, ip=ip, creado_en__gte=desde).count()


@dataclass(frozen=True)
class EstadoIp:
    """Qué exige el inicio de sesión a esta conexión (Robotic Systems: CAPTCHA y límite por IP)."""

    fallos: int
    pide_captcha: bool
    frenada: bool
    minutos_ventana: int


def estado_ip(request, ahora=None):
    politica = PoliticaAcceso.vigente()
    fallos = fallos_de_ip(ip_de(request), politica, ahora)
    return EstadoIp(fallos=fallos, pide_captcha=fallos >= politica.captcha_tras,
                    frenada=fallos >= politica.max_intentos_ip, minutos_ventana=politica.ventana_ip_minutos)


def registrar_fallo_sin_cuenta(email, request, detalle):
    """Un intento rechazado antes de mirar la contraseña (CAPTCHA mal resuelto). Cuenta para la IP."""
    _evento(EventoAcceso.FALLIDO, email or "", None, request, detalle)
    _revisar_si_frenar_ip(request)


def _revisar_si_frenar_ip(request):
    """Justo al llegar al límite, deja el evento «IP frenada» y avisa a Supervisores y Administradores."""
    if request is None:
        return
    politica = PoliticaAcceso.vigente()
    ip = ip_de(request)
    if fallos_de_ip(ip, politica) == politica.max_intentos_ip:
        _evento(EventoAcceso.IP_FRENADA, "", None, request, f"{politica.max_intentos_ip} fallos en "
                f"{politica.ventana_ip_minutos} min")
        avisar_ip_frenada(ip, politica.max_intentos_ip, politica.ventana_ip_minutos, request)


def _evento(tipo, correo, usuario=None, request=None, detalle=""):
    """Deja constancia de un intento fallido o de un bloqueo (pantalla «Seguridad de acceso»)."""
    return EventoAcceso.objects.create(tipo=tipo, correo=correo[:254], usuario=usuario,
                                       ip=ip_de(request) if request is not None else None, detalle=detalle[:120])


def _registrar_fallo(usuario, ahora, request=None):
    """Suma un intento fallido y bloquea la cuenta si se llegó al máximo de SU política.

    Cada fallo queda en EventoAcceso. Al bloquearse, además se avisa por correo al Supervisor y al
    Administrador (retroalimentación escrita de Robotic Systems).
    """
    if usuario.bloqueado_hasta is not None and usuario.bloqueado_hasta <= ahora:
        # Un bloqueo anterior ya venció: se parte de cero.
        usuario.intentos_fallidos = 0
        usuario.bloqueado_hasta = None

    politica = politica_de(usuario)
    usuario.intentos_fallidos += 1
    bloquea = usuario.intentos_fallidos >= politica.max_intentos
    if bloquea:
        usuario.bloqueado_hasta = ahora + timedelta(minutes=politica.minutos_bloqueo)
    usuario.save(update_fields=["intentos_fallidos", "bloqueado_hasta"])
    _evento(EventoAcceso.FALLIDO, usuario.email, usuario, request,
            f"Intento {usuario.intentos_fallidos} de {politica.max_intentos}")
    if bloquea:
        _evento(EventoAcceso.BLOQUEO, usuario.email, usuario, request, f"{politica.minutos_bloqueo} minutos")
        avisar_bloqueo(usuario, politica.minutos_bloqueo, ip_de(request) if request is not None else None, request)


def _registrar_exito(usuario):
    """Un acceso correcto borra el historial de fallos."""
    usuario.intentos_fallidos = 0
    usuario.bloqueado_hasta = None
    usuario.save(update_fields=["intentos_fallidos", "bloqueado_hasta"])


def autenticar(email, password, request=None, ahora=None):
    """Verifica las credenciales aplicando la política de bloqueo.

    `ahora` solo se usa en las pruebas, para simular el paso del tiempo sin esperar.
    """
    ahora = ahora or timezone.now()
    email = (email or "").strip().lower()
    usuario = Usuario.objects.filter(email=email).first()

    # 1. Una cuenta bloqueada se rechaza antes de mirar la contraseña (aunque sea correcta).
    if usuario is not None and esta_bloqueado(usuario, ahora):
        _evento(EventoAcceso.FALLIDO, email, usuario, request, "Con la cuenta ya bloqueada")
        _revisar_si_frenar_ip(request)
        return ResultadoAcceso(bloqueado=True, minutos_restantes=minutos_restantes(usuario, ahora))

    # 2. Verificación de credenciales (también rechaza cuentas inactivas).
    autenticado = authenticate(request, email=email, password=password)
    if autenticado is not None:
        _registrar_exito(autenticado)
        return ResultadoAcceso(usuario=autenticado)

    # 3. Falló. Si no existe la cuenta no hay nada que contar, pero la respuesta es idéntica.
    #    El intento igual queda registrado: muchos correos inexistentes seguidos delatan un ataque.
    if usuario is None:
        _evento(EventoAcceso.FALLIDO, email, None, request, "Correo no registrado")
        _revisar_si_frenar_ip(request)
        return ResultadoAcceso()

    _registrar_fallo(usuario, ahora, request)
    _revisar_si_frenar_ip(request)
    if esta_bloqueado(usuario, ahora):
        return ResultadoAcceso(bloqueado=True, minutos_restantes=minutos_restantes(usuario, ahora))
    return ResultadoAcceso()
