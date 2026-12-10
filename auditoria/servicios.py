"""Registro de auditoría (RF-20 · RN-08 · CU-15).

Es el contrato K-4 del plan de trabajo: los módulos de usuarios, recetas, producción y
alertas llaman a `registrar()` después de cada acción administrativa, DENTRO de la misma
transacción que el cambio. Así, si el cambio falla, tampoco queda el evento, y viceversa.

Uso típico (en un servicio de otro módulo):

    from auditoria.servicios import AccionAuditoria, instantanea, registrar

    antes = instantanea(receta, CAMPOS_RECETA)
    ...  # se modifica y guarda la receta
    registrar(admin, AccionAuditoria.MODIFICACION, "receta", receta.pk,
              antes=antes, despues=instantanea(receta, CAMPOS_RECETA), request=request)
"""

import ipaddress

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from .models import AccionAuditoria, EventoAuditoria

__all__ = ["AccionAuditoria", "instantanea", "ip_de", "registrar", "solo_cambios"]


def instantanea(objeto, campos):
    """Copia los campos indicados de un objeto a un diccionario apto para JSON.

    Se eligen los campos a mano a propósito: así nunca se audita por error un dato
    sensible, como el hash de la contraseña. Las llaves foráneas se guardan por su
    texto (str), que es lo que una persona entiende al leer la bitácora.
    """
    datos = {}
    for campo in campos:
        valor = getattr(objeto, campo)
        if hasattr(valor, "pk"):  # es otro modelo (p. ej. usuario.rol)
            valor = str(valor)
        datos[campo] = valor
    return datos


def solo_cambios(antes, despues):
    """Deja únicamente los campos que cambiaron, en ambos diccionarios."""
    if antes is None or despues is None:
        return antes, despues
    claves = [c for c in despues if antes.get(c) != despues.get(c)]
    return {c: antes.get(c) for c in claves}, {c: despues.get(c) for c in claves}


def ip_de(request):
    """IP de quien hace la petición, o None si no hay petición (p. ej., un comando).

    En Azure (IP_DESDE_PROXY) se usa la última entrada de X-Forwarded-For, la que agrega el balanceador,
    sin el puerto («203.0.113.7:51234» → «203.0.113.7»). Las entradas anteriores no se usan: las puede
    escribir cualquiera para hacerse pasar por otra IP.
    """
    if request is None:
        return None
    if settings.IP_DESDE_PROXY and request.META.get("HTTP_X_FORWARDED_FOR"):
        ultima = request.META["HTTP_X_FORWARDED_FOR"].split(",")[-1].strip()
        candidata = ultima[1:].split("]")[0] if ultima.startswith("[") else (
            ultima.rsplit(":", 1)[0] if ultima.count(":") == 1 else ultima)
        try:
            return str(ipaddress.ip_address(candidata))
        except ValueError:
            pass
    return request.META.get("REMOTE_ADDR") or None


def registrar(usuario, accion, entidad, entidad_id=None, antes=None, despues=None, request=None):
    """Guarda un evento en la bitácora y lo devuelve.

    - `accion`: una constante de AccionAuditoria (p. ej. AccionAuditoria.CREACION).
    - `entidad`: nombre de la tabla auditada ("usuario", "receta", ...).
    - `antes` / `despues`: diccionarios (usar instantanea()); en una modificación se
      guardan solo los campos que cambiaron.
    Si una modificación no cambió nada, no se registra nada y devuelve None.
    """
    try:
        fila_accion = AccionAuditoria.objects.get(nombre=accion)
    except AccionAuditoria.DoesNotExist:
        raise ImproperlyConfigured(f"Acción de auditoría desconocida: {accion!r}") from None

    if accion == AccionAuditoria.MODIFICACION:
        antes, despues = solo_cambios(antes, despues)
        if not despues:
            return None

    return EventoAuditoria.objects.create(
        usuario=usuario,
        accion=fila_accion,
        entidad=entidad,
        entidad_id=entidad_id,
        valor_previo=antes,
        valor_nuevo=despues,
        ip_origen=ip_de(request),
    )
