"""Formularios de la gestión de recetas (CU-10)."""

from decimal import Decimal

from django import forms
from django.db.models import Q

from .models import EstadoReceta, Receta

# Mismo rango que la base de datos y que la inspección: [0, 360) con 2 decimales.
ANGULO_MAXIMO = Decimal("359.99")
AYUDA_ANGULO = "Ángulo en grados, entre 0 y 359,99."


def _campo_decimal(etiqueta, minimo, maximo=None, ayuda=""):
    return forms.DecimalField(
        label=etiqueta, max_digits=6, decimal_places=2, min_value=minimo, max_value=maximo, help_text=ayuda,
        widget=forms.NumberInput(attrs={"class": "form-control", "step": "0.01"}),
    )


class FormularioReceta(forms.Form):
    """Campos editables de una receta. Lo usan la edición y, ampliado, la creación."""

    espesor_mm = _campo_decimal("Espesor (mm)", Decimal("0.01"))
    materialidad = forms.CharField(
        label="Materialidad", max_length=60,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Ej.: SAE 1008"}),
    )
    limite_min = _campo_decimal("Límite mínimo (°)", Decimal(0), ANGULO_MAXIMO, AYUDA_ANGULO)
    limite_max = _campo_decimal("Límite máximo (°)", Decimal(0), ANGULO_MAXIMO, AYUDA_ANGULO)
    # Robotic Systems (9-12-2026): ángulo ideal de salida y rendimiento de la palanquilla.
    angulo_ideal = _campo_decimal("Ángulo ideal de salida (°)", Decimal(0), ANGULO_MAXIMO,
                                  "El ángulo en que conviene que salga la cabeza del alambrón; dentro de los límites.")
    rendimiento_km = _campo_decimal("Rendimiento (km por palanquilla)", Decimal("0.01"), Decimal("9999.99"),
                                    "Kilómetros de alambrón que rinde una palanquilla de 12 m con esta receta.")

    def clean(self):
        """RN-01: el error se muestra junto al campo (CU-10, flujo alternativo 1)."""
        datos = super().clean()
        minimo, maximo = datos.get("limite_min"), datos.get("limite_max")
        # Si algún límite ya tuvo error propio (vacío, fuera de rango), no está en `datos`.
        if minimo is not None and maximo is not None and minimo >= maximo:
            self.add_error("limite_min", "El límite mínimo debe ser menor que el límite máximo.")
        ideal = datos.get("angulo_ideal")
        if (ideal is not None and minimo is not None and maximo is not None and minimo < maximo
                and not minimo <= ideal <= maximo):
            self.add_error("angulo_ideal", "El ángulo ideal debe estar entre el límite mínimo y el máximo.")
        return datos


class FormularioNuevaReceta(FormularioReceta):
    """CU-10: alta de receta. Agrega el código y si queda habilitada."""

    codigo = forms.CharField(
        label="Código", max_length=30,
        widget=forms.TextInput(attrs={"class": "form-control", "autocomplete": "off", "placeholder": "Ej.: R-06"}),
    )
    habilitada = forms.BooleanField(
        label="Habilitada para crear lotes", required=False, initial=True,
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )

    field_order = ["codigo", "espesor_mm", "materialidad", "limite_min", "limite_max", "angulo_ideal",
                   "rendimiento_km", "habilitada"]

    def clean_codigo(self):
        codigo = self.cleaned_data["codigo"].strip().upper()
        # Se compara ya normalizado, igual que Receta.save(): «r-06» y «R-06» son la misma receta.
        if Receta.objects.filter(codigo=codigo).exists():
            raise forms.ValidationError("Ya existe una receta con este código.")
        return codigo


class FiltroRecetas(forms.Form):
    """Búsqueda en el listado. Todos los campos son opcionales."""

    q = forms.CharField(
        label="Buscar", required=False, max_length=60,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Código o materialidad"}),
    )
    estado = forms.ModelChoiceField(
        queryset=EstadoReceta.objects.all(), required=False, empty_label="Todos",
        widget=forms.Select(attrs={"class": "form-select"}),
    )

    def filtrar(self, recetas):
        """Aplica los filtros que vengan llenos. Usar solo si is_valid()."""
        datos = self.cleaned_data
        if datos.get("q"):
            recetas = recetas.filter(Q(codigo__icontains=datos["q"]) | Q(materialidad__icontains=datos["q"]))
        if datos.get("estado"):
            recetas = recetas.filter(estado=datos["estado"])
        return recetas
