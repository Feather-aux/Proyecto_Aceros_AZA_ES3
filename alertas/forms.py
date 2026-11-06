from django import forms

from .reglas import UMBRAL_MAXIMO, UMBRAL_MINIMO, validar_umbral


class FormularioUmbral(forms.Form):
    """CU-12: umbral de cercanía al límite, en grados."""

    umbral = forms.DecimalField(
        label="Umbral preventivo (grados)",
        max_digits=5,
        decimal_places=2,
        help_text=f"Entre {int(UMBRAL_MINIMO)} y {int(UMBRAL_MAXIMO)}. Con 0 se desactivan las alertas preventivas.",
        widget=forms.NumberInput(attrs={"class": "form-control", "step": "0.1"}),
    )

    def clean_umbral(self):
        try:
            return validar_umbral(self.cleaned_data["umbral"])
        except ValueError as error:
            raise forms.ValidationError(str(error)) from None
