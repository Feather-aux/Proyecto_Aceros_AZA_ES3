from django import forms

from . import selectores


class FiltroHistorialForm(forms.Form):
    """Filtros combinados del historial (RF-14)."""

    desde = forms.DateField(
        label="Desde", required=False, input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
    )
    hasta = forms.DateField(
        label="Hasta (inclusive)", required=False, input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
    )
    lote = forms.ModelChoiceField(
        label="Lote", required=False, empty_label="Todos", queryset=None
    )
    receta = forms.ModelChoiceField(
        label="Receta", required=False, empty_label="Todas", queryset=None
    )
    estado = forms.ModelChoiceField(
        label="Estado", required=False, empty_label="Todos", queryset=None
    )
    operador = forms.ModelChoiceField(  # SC-01: inspecciones a cargo de un operador
        label="Operador", required=False, empty_label="Todos", queryset=None
    )
    solo_turno = forms.BooleanField(label="Solo el turno actual", required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["lote"].queryset = selectores.todos_los_lotes()
        self.fields["receta"].queryset = selectores.todas_las_recetas()
        self.fields["estado"].queryset = selectores.todos_los_estados()
        self.fields["operador"].queryset = selectores.todos_los_operadores()
        self.fields["operador"].label_from_instance = lambda usuario: usuario.nombre_completo
        for nombre, campo in self.fields.items():
            clase = "form-check-input" if nombre == "solo_turno" else "form-control"
            if nombre in ("lote", "receta", "estado", "operador"):
                clase = "form-select"
            campo.widget.attrs["class"] = clase

    def clean(self):
        datos = super().clean()
        if datos.get("desde") and datos.get("hasta") and datos["desde"] > datos["hasta"]:
            raise forms.ValidationError("La fecha inicial no puede ser posterior a la final.")
        return datos
