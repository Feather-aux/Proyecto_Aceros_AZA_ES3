"""Formularios de los módulos 11 y 12 (período e indicadores, comparación de recetas)."""

from django import forms

from recetas.models import Receta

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
