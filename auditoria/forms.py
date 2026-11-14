"""Filtros de la consulta de auditoría (RF-20)."""

from django import forms
from django.contrib.auth import get_user_model

from aceros_aza.fechas import filtro_por_dias

from .models import AccionAuditoria, EventoAuditoria


class FiltroAuditoria(forms.Form):
    """Todos los campos son opcionales: sin filtros se muestra la bitácora completa."""

    usuario = forms.ModelChoiceField(
        queryset=get_user_model().objects.all(), required=False, empty_label="Todos",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    accion = forms.ModelChoiceField(
        label="Acción", queryset=AccionAuditoria.objects.all(), required=False, empty_label="Todas",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    entidad = forms.ChoiceField(required=False, widget=forms.Select(attrs={"class": "form-select"}))
    desde = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date", "class": "form-control"}))
    hasta = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date", "class": "form-control"}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Las entidades se leen de la propia bitácora: aparecen solas a medida que
        # otros módulos (recetas, lotes...) empiecen a registrar eventos.
        entidades = EventoAuditoria.objects.order_by("entidad").values_list("entidad", flat=True).distinct()
        self.fields["entidad"].choices = [("", "Todas")] + [(e, e) for e in entidades]

    def clean(self):
        datos = super().clean()
        desde, hasta = datos.get("desde"), datos.get("hasta")
        if desde and hasta and desde > hasta:
            raise forms.ValidationError("La fecha «desde» no puede ser posterior a la fecha «hasta».")
        return datos

    def filtrar(self, eventos):
        """Aplica a la consulta los filtros que vengan llenos. Usar solo si is_valid()."""
        datos = self.cleaned_data
        if datos.get("usuario"):
            eventos = eventos.filter(usuario=datos["usuario"])
        if datos.get("accion"):
            eventos = eventos.filter(accion=datos["accion"])
        if datos.get("entidad"):
            eventos = eventos.filter(entidad=datos["entidad"])
        # Rango de instantes y no ocurrido_en__date: así PostgreSQL puede usar el índice.
        return eventos.filter(**filtro_por_dias("ocurrido_en", datos.get("desde"), datos.get("hasta")))
