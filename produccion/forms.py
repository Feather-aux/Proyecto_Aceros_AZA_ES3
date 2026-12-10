"""Formularios de la gestión de lotes (CU-14) y de los turnos de operador (SC-01)."""

from datetime import timedelta

from django import forms
from django.db import models
from django.utils import timezone

from aceros_aza.fechas import inicio_del_dia
from recetas.models import EstadoReceta, Receta
from usuarios.models import EstadoUsuario, Rol, Usuario

from . import asignaciones
from .models import EstadoLote, Lote


class OperadorChoiceField(forms.ModelChoiceField):
    """Lista de operadores que muestra el nombre y no el correo."""

    def label_from_instance(self, obj):
        return obj.nombre_completo


class FormularioNuevoLote(forms.Form):
    """CU-14 y HU12: el Administrador abre un lote eligiendo una receta habilitada."""

    codigo = forms.CharField(
        label="Código del lote", max_length=30, required=False,
        help_text="Déjalo vacío para que el sistema lo genere con la receta y la fecha, p. ej. R06-20261209-01 "
                  "(«código que habla», Robotic Systems).",
        widget=forms.TextInput(attrs={
            "class": "form-control", "autocomplete": "off", "placeholder": "Automático: RECETA-AAAAMMDD-NN",
        }),
    )
    receta = forms.ModelChoiceField(
        label="Receta",
        # RN-03: solo las recetas habilitadas aparecen en la lista.
        queryset=Receta.objects.filter(estado__nombre=EstadoReceta.HABILITADA),
        empty_label="Selecciona una receta",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    usuario = OperadorChoiceField(
        label="Operador a cargo", required=False, empty_label="Sin asignar",
        queryset=Usuario.objects.filter(rol__nombre=Rol.OPERADOR, estado__nombre=EstadoUsuario.ACTIVO)
                                .order_by("nombre_completo"),
        widget=forms.Select(attrs={"class": "form-select"}),
    )

    def clean_codigo(self):
        codigo = self.cleaned_data["codigo"].strip().upper()
        if not codigo:
            return ""  # lo genera gestion.crear_lote() con la receta elegida
        # Se compara ya normalizado, igual que Lote.save().
        if Lote.objects.filter(codigo=codigo).exists():
            raise forms.ValidationError("Ya existe un lote con este código.")
        return codigo

    def clean_usuario(self):
        """RN-09 (D-15): el error queda junto al campo «Operador a cargo», no al final del formulario."""
        operador = self.cleaned_data["usuario"]
        if operador is not None:
            otro = asignaciones.turno_que_se_cruza(operador, timezone.now())
            if otro is not None:
                raise forms.ValidationError(
                    f"{operador.nombre_completo} ya está a cargo del lote {otro.lote.codigo}: "
                    "debe entregar ese turno antes de tomar otro lote."
                )
        return operador


class FiltroLotes(forms.Form):
    """Búsqueda en el listado. Todos los campos son opcionales."""

    q = forms.CharField(
        label="Buscar", required=False, max_length=30,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Código del lote"}),
    )
    receta = forms.ModelChoiceField(
        queryset=Receta.objects.all(), required=False, empty_label="Todas",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    estado = forms.ModelChoiceField(
        queryset=EstadoLote.objects.all(), required=False, empty_label="Todos",
        widget=forms.Select(attrs={"class": "form-select"}),
    )

    def filtrar(self, lotes):
        """Aplica los filtros que vengan llenos. Usar solo si is_valid()."""
        datos = self.cleaned_data
        if datos.get("q"):
            lotes = lotes.filter(codigo__icontains=datos["q"])
        if datos.get("receta"):
            lotes = lotes.filter(receta=datos["receta"])
        if datos.get("estado"):
            lotes = lotes.filter(estado=datos["estado"])
        return lotes


# ---------- Turnos de operador (SC-01) ----------

def _operadores(solo_activos=True):
    consulta = Usuario.objects.filter(rol__nombre=Rol.OPERADOR)
    if solo_activos:
        consulta = consulta.filter(estado__nombre=EstadoUsuario.ACTIVO)
    return consulta.order_by("nombre_completo")


def _campo_fecha_hora(etiqueta):
    return forms.DateTimeField(
        label=etiqueta, input_formats=["%Y-%m-%dT%H:%M"],
        widget=forms.DateTimeInput(attrs={"type": "datetime-local", "class": "form-control"}, format="%Y-%m-%dT%H:%M"),
    )


class FormularioAsignarOperador(forms.Form):
    """Un Supervisor o Administrador deja a un operador a cargo de un lote abierto, desde ahora."""

    operador = OperadorChoiceField(
        label="Operador", queryset=_operadores(), empty_label="Selecciona un operador",
        widget=forms.Select(attrs={"class": "form-select form-select-sm"}),
    )


class FormularioTurnoRetroactivo(forms.Form):
    """RF-27: turno pasado que no se marcó. Las horas se interpretan en hora de Santiago."""

    lote = forms.ModelChoiceField(
        label="Lote", queryset=Lote.objects.order_by("-fecha_inicio", "-id"), empty_label="Selecciona un lote",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    operador = OperadorChoiceField(
        label="Operador", queryset=_operadores(solo_activos=False), empty_label="Selecciona un operador",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    inicio = _campo_fecha_hora("Inicio")
    fin = _campo_fecha_hora("Término")

    def clean(self):
        datos = super().clean()
        if datos.get("inicio") and datos.get("fin") and datos["inicio"] >= datos["fin"]:
            self.add_error("fin", "El término debe ser posterior al inicio.")
        return datos


class FiltroTurnos(forms.Form):
    """Búsqueda en el historial de turnos. Todos los campos son opcionales."""

    operador = OperadorChoiceField(
        label="Operador", queryset=_operadores(solo_activos=False), required=False, empty_label="Todos",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    lote = forms.ModelChoiceField(
        label="Lote", queryset=Lote.objects.order_by("-fecha_inicio", "-id"), required=False, empty_label="Todos",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    desde = forms.DateField(
        label="Desde", required=False, input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(attrs={"type": "date", "class": "form-control"}, format="%Y-%m-%d"),
    )
    hasta = forms.DateField(
        label="Hasta (inclusive)", required=False, input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(attrs={"type": "date", "class": "form-control"}, format="%Y-%m-%d"),
    )

    def clean(self):
        datos = super().clean()
        if datos.get("desde") and datos.get("hasta") and datos["desde"] > datos["hasta"]:
            raise forms.ValidationError("La fecha inicial no puede ser posterior a la final.")
        return datos

    def filtrar(self, turnos):
        """Turnos que se cruzan con el período (los que empezaron antes y siguen, también)."""
        datos = self.cleaned_data
        if datos.get("operador"):
            turnos = turnos.filter(operador=datos["operador"])
        if datos.get("lote"):
            turnos = turnos.filter(lote=datos["lote"])
        if datos.get("hasta"):
            turnos = turnos.filter(inicio__lt=inicio_del_dia(datos["hasta"] + timedelta(days=1)))
        if datos.get("desde"):
            turnos = turnos.filter(models.Q(fin__isnull=True) | models.Q(fin__gt=inicio_del_dia(datos["desde"])))
        return turnos
