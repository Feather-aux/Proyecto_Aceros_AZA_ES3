"""Formularios de los módulos 11 y 12 (período e indicadores, comparación de recetas)."""

import calendar
from datetime import date

from django import forms
from django.utils import timezone

from recetas.models import Receta
from usuarios.models import Rol, Usuario

MIN_RECETAS = 2
MAX_RECETAS = 8  # más barras que esto ya no se leen en el gráfico


class PeriodoForm(forms.Form):
    """Período del dashboard. Vacío = todo el historial. Las fechas son días en hora de Santiago."""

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


class CompararForm(PeriodoForm):
    """Elige entre 2 y 8 recetas para compararlas (CU-07)."""

    recetas = forms.ModelMultipleChoiceField(
        label="Recetas a comparar", queryset=Receta.objects.none(),
        widget=forms.SelectMultiple(attrs={"class": "form-select", "size": 8}),
        help_text=f"Elige entre {MIN_RECETAS} y {MAX_RECETAS} (Ctrl o Cmd + clic para varias).",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # También las deshabilitadas: siguen teniendo inspecciones históricas (RN-03).
        self.fields["recetas"].queryset = Receta.objects.order_by("codigo")

    def clean_recetas(self):
        recetas = list(self.cleaned_data["recetas"])
        if not MIN_RECETAS <= len(recetas) <= MAX_RECETAS:
            raise forms.ValidationError(f"Elige entre {MIN_RECETAS} y {MAX_RECETAS} recetas.")
        return recetas


class OperadorMultipleChoiceField(forms.ModelMultipleChoiceField):
    def label_from_instance(self, obj):
        return obj.nombre_completo if obj.is_active else f"{obj.nombre_completo} (inactivo)"


class CompararOperadoresForm(PeriodoForm):
    """SC-01 (RF-25): elige entre 2 y 8 operadores para comparar sus indicadores en un período."""

    operadores = OperadorMultipleChoiceField(
        label="Operadores a comparar", queryset=Usuario.objects.none(),
        widget=forms.SelectMultiple(attrs={"class": "form-select", "size": 8}),
        help_text=f"Elige entre {MIN_RECETAS} y {MAX_RECETAS} (Ctrl o Cmd + clic para varios).",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # También los inactivos: tienen inspecciones históricas.
        operadores = Usuario.objects.filter(rol__nombre=Rol.OPERADOR)
        self.fields["operadores"].queryset = operadores.order_by("nombre_completo")

    def clean_operadores(self):
        operadores = list(self.cleaned_data["operadores"])
        if not MIN_RECETAS <= len(operadores) <= MAX_RECETAS:
            raise forms.ValidationError(f"Elige entre {MIN_RECETAS} y {MAX_RECETAS} operadores.")
        return operadores


class MesForm(forms.Form):
    """HU16: mes de «Mis indicadores». Vacío = el mes actual."""

    mes = forms.CharField(
        label="Mes", required=False,
        widget=forms.DateInput(attrs={"type": "month", "class": "form-control"}),
    )

    def clean_mes(self):
        texto = self.cleaned_data.get("mes") or ""
        if not texto:
            hoy = timezone.localdate()
            return date(hoy.year, hoy.month, 1)
        try:
            anio, mes = (int(parte) for parte in texto.split("-"))
            primero = date(anio, mes, 1)
        except ValueError:
            raise forms.ValidationError("Elige un mes válido.") from None
        if primero > timezone.localdate():
            raise forms.ValidationError("El mes no puede ser futuro.")
        return primero

    @staticmethod
    def ultimo_dia(primero):
        return date(primero.year, primero.month, calendar.monthrange(primero.year, primero.month)[1])
