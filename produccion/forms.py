"""Formularios de la gestión de lotes (CU-14)."""

from django import forms

from recetas.models import EstadoReceta, Receta
from usuarios.models import EstadoUsuario, Rol, Usuario

from .models import EstadoLote, Lote


class OperadorChoiceField(forms.ModelChoiceField):
    """Lista de operadores que muestra el nombre y no el correo."""

    def label_from_instance(self, obj):
        return obj.nombre_completo


class FormularioNuevoLote(forms.Form):
    """CU-14 y HU12: el Administrador abre un lote eligiendo una receta habilitada."""

    codigo = forms.CharField(
        label="Código del lote", max_length=30,
        widget=forms.TextInput(attrs={
            "class": "form-control", "autocomplete": "off", "placeholder": "Ej.: L-2026-001",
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
        # Se compara ya normalizado, igual que Lote.save().
        if Lote.objects.filter(codigo=codigo).exists():
            raise forms.ValidationError("Ya existe un lote con este código.")
        return codigo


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
