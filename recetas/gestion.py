"""Gestión de recetas por el Administrador (CU-10 · RF-09 · HU08 · CP-17 · CP-20).

Reglas:
- El Administrador registra y edita el espesor, la materialidad y los límites de tolerancia.
- El límite mínimo debe ser menor que el máximo (RN-01): lo revisa el formulario y,
  como última defensa, la restricción CHECK de la base de datos.
- El código no se edita: es la clave con que el sistema de captura y los reportes
  identifican la receta. Si está mal, se deshabilita y se crea otra.
- Las recetas se habilitan y deshabilitan, nunca se borran. Los lotes que ya usan una
  receta deshabilitada la conservan; solo no se crean lotes nuevos con ella (RN-03).
- Editar los límites no cambia el historial: cada inspección guarda los límites con que
  se evaluó (RN-02).
- Cada cambio queda en la bitácora de auditoría (RF-20), en la misma transacción.
"""

from django.db import transaction

from auditoria.servicios import AccionAuditoria, instantanea, registrar

from .models import EstadoReceta, Receta

CAMPOS_AUDITADOS = ["codigo", "espesor_mm", "materialidad", "limite_min", "limite_max", "angulo_ideal",
                    "rendimiento_km", "estado"]
CAMPOS_EDITABLES = ["espesor_mm", "materialidad", "limite_min", "limite_max", "angulo_ideal", "rendimiento_km"]


def crear_receta(codigo, espesor_mm, materialidad, limite_min, limite_max, habilitada, por, request=None,
                 angulo_ideal=None, rendimiento_km=None):
    """Registra una receta nueva, habilitada o no, y deja el evento «Creación» en la bitácora."""
    nombre_estado = EstadoReceta.HABILITADA if habilitada else EstadoReceta.DESHABILITADA
    with transaction.atomic():
        receta = Receta.objects.create(
            codigo=codigo, espesor_mm=espesor_mm, materialidad=materialidad,
            limite_min=limite_min, limite_max=limite_max, angulo_ideal=angulo_ideal, rendimiento_km=rendimiento_km,
            estado=EstadoReceta.objects.get(nombre=nombre_estado),
        )
        receta.refresh_from_db()  # la foto debe mostrar lo guardado: 6 → 6.00
        registrar(por, AccionAuditoria.CREACION, "receta", receta.pk,
                  despues=instantanea(receta, CAMPOS_AUDITADOS), request=request)
    return receta


def editar_receta(receta, datos, por, request=None):
    """Cambia los campos editables. `datos` es un diccionario con CAMPOS_EDITABLES."""
    with transaction.atomic():
        antes = instantanea(receta, CAMPOS_AUDITADOS)
        for campo in CAMPOS_EDITABLES:
            setattr(receta, campo, datos[campo])
        receta.save(update_fields=[*CAMPOS_EDITABLES, "modificada_en"])
        receta.refresh_from_db()
        registrar(por, AccionAuditoria.MODIFICACION, "receta", receta.pk,
                  antes=antes, despues=instantanea(receta, CAMPOS_AUDITADOS), request=request)
    return receta


def cambiar_estado(receta, habilitada, por, request=None):
    """Habilita o deshabilita la receta. Si ya estaba así, no hace nada ni audita."""
    nombre_estado = EstadoReceta.HABILITADA if habilitada else EstadoReceta.DESHABILITADA
    if receta.estado.nombre == nombre_estado:
        return receta

    with transaction.atomic():
        antes = instantanea(receta, ["estado"])
        receta.estado = EstadoReceta.objects.get(nombre=nombre_estado)
        receta.save(update_fields=["estado", "modificada_en"])
        accion = AccionAuditoria.ACTIVACION if habilitada else AccionAuditoria.DESACTIVACION
        registrar(por, accion, "receta", receta.pk,
                  antes=antes, despues=instantanea(receta, ["estado"]), request=request)
    return receta
