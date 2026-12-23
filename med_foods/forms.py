"""Forms of the food pages: they only shape the input; the service validates and authorizes."""

from __future__ import annotations

from decimal import Decimal

from django import forms
from django.utils.translation import gettext_lazy as _

from skeleton.service_api import InvalidInput
from skeleton.web.form_widgets import ChoiceCards

from .compute import per_100g
from .models import LabelSource
from .nutrients import BY_CODE

# The nutrients of the Brazilian nutrition label (RDC 429/2020 and IN 75/2020 of Anvisa), energy and
# macronutrients first; a manual food uses the same fields per 100 g.
LABEL_NUTRIENTS = (
    "energy_kcal",
    "protein_g",
    "carbohydrate_g",
    "lipid_g",
    "total_sugar_g",
    "added_sugar_g",
    "saturated_g",
    "trans_g",
    "fiber_g",
    "sodium_mg",
)
SEARCH_LENGTH = 100


class SetupForm(forms.Form):
    member_groups = forms.MultipleChoiceField(
        label=_("Grupos com acesso"), required=False, widget=forms.CheckboxSelectMultiple
    )

    # The groups of the suite's access profiles the field comes with, checked: the clinical ones.
    profile_defaults = {
        "member_groups": (
            "med_patients.health_professional",
            "med_patients.physician",
            "med_nutrition.nutritionist",
            "med_nutrition.nutrologist",
        )
    }

    def __init__(self, *args, groups=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["member_groups"].choices = [(str(group.sysid), group.name) for group in groups]


class SearchForm(forms.Form):
    q = forms.CharField(label=_("Alimento"), max_length=SEARCH_LENGTH, required=False)
    source = forms.ChoiceField(label=_("Tabela"), required=False)
    group = forms.ChoiceField(label=_("Grupo"), required=False)

    def __init__(self, *args, sources=(), groups=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["source"].choices = [("", _("Todas")), ("custom", _("Da clínica"))] + [
            (item.code, item.name) for item in sources
        ]
        self.fields["group"].choices = [("", _("Todos"))] + [(item.code, item.name) for item in groups]


def _nutrient_field(code: str) -> forms.DecimalField:
    nutrient = BY_CODE[code]
    return forms.DecimalField(
        label=f"{nutrient.label} ({nutrient.unit})",
        required=code == "energy_kcal",
        min_value=Decimal(0),
        max_digits=12,
        decimal_places=3,
        localize=True,
    )


class CustomFoodForm(forms.Form):
    """A food of the clinic: a label (values per serving) or a manual record (values per 100 g)."""

    label_source = forms.ChoiceField(
        label=_("De onde vêm os valores"),
        choices=((LabelSource.LABEL, _("Rótulo")), (LabelSource.MANUAL, _("Outra fonte"))),
        widget=ChoiceCards(
            descriptions={LabelSource.LABEL: _("Valores por porção"), LabelSource.MANUAL: _("Valores por 100 g")}
        ),
        initial=LabelSource.LABEL,
    )
    name = forms.CharField(label=_("Nome"), max_length=200)
    brand = forms.CharField(label=_("Marca (opcional)"), max_length=120, required=False)
    group_code = forms.ChoiceField(label=_("Grupo (opcional)"), required=False)
    serving_grams = forms.DecimalField(
        label=_("Tamanho da porção (g ou ml)"),
        required=False,
        min_value=Decimal("0.001"),
        max_digits=9,
        decimal_places=3,
        localize=True,
    )
    serving_label = forms.CharField(label=_("Medida caseira (opcional)"), max_length=120, required=False)

    sections = (
        (
            _("Alimento"),
            (
                ("label_source", 12),
                ("name", 6),
                ("brand", 3),
                ("group_code", 3),
                ("serving_grams", 4),
                ("serving_label", 8),
            ),
        ),
        (_("Valores"), tuple((code, 6 if code in ("fiber_g", "sodium_mg") else 3) for code in LABEL_NUTRIENTS)),
    )

    def __init__(self, *args, groups=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["group_code"].choices = [("", _("Sem grupo"))] + [(item.code, item.name) for item in groups]
        for code in LABEL_NUTRIENTS:
            self.fields[code] = _nutrient_field(code)
        for name in ("name", "brand", "serving_label"):
            self.fields[name].widget.attrs["autocomplete"] = "off"

    def clean(self):
        values = super().clean()
        if values.get("label_source") == LabelSource.LABEL and not values.get("serving_grams"):
            self.add_error("serving_grams", _("Um rótulo precisa da porção."))
        return values

    def per_100g(self) -> tuple[tuple[str, Decimal], ...]:
        """The nutrients per 100 g: the label's values converted from the serving, or the manual ones."""
        values = {code: self.cleaned_data[code] for code in LABEL_NUTRIENTS if self.cleaned_data.get(code) is not None}
        if self.cleaned_data["label_source"] == LabelSource.LABEL:
            values = per_100g(values, self.cleaned_data["serving_grams"])
        return tuple((code, value.quantize(Decimal("0.001"))) for code, value in values.items())

    @classmethod
    def initial_for(cls, food) -> dict:
        """The form of a stored food: always per 100 g (the label is stored converted)."""
        initial = {
            "label_source": LabelSource.MANUAL,
            "name": food.name,
            "brand": food.brand,
            "group_code": food.group_code,
            "serving_grams": food.serving_grams,
            "serving_label": food.serving_label,
        }
        initial.update({code: value for code, value in food.nutrients})
        return initial


class MeasureForm(forms.Form):
    label = forms.CharField(
        label=_("Medida caseira"), max_length=120, widget=forms.TextInput(attrs={"autocomplete": "off"})
    )
    grams = forms.DecimalField(
        label=_("Gramas"), min_value=Decimal("0.001"), max_digits=9, decimal_places=3, localize=True
    )
    sections = (("", (("label", 8), ("grams", 4))),)


class RecipeForm(forms.Form):
    """A recipe of the clinic (RF-21): the ingredients are added on the page of the recipe."""

    name = forms.CharField(label=_("Nome"), max_length=200)
    servings = forms.IntegerField(label=_("Porções"), min_value=1, max_value=200, initial=1)
    yield_grams = forms.DecimalField(
        label=_("Peso depois de pronta, em gramas (opcional)"),
        required=False,
        min_value=Decimal("0.001"),
        max_digits=9,
        decimal_places=3,
        localize=True,
        help_text=_("Em branco, vale a soma dos ingredientes."),
    )
    group_code = forms.ChoiceField(label=_("Grupo de substituição (opcional)"), required=False)
    instructions = forms.CharField(
        label=_("Modo de preparo (opcional)"),
        max_length=5000,
        required=False,
        widget=forms.Textarea(attrs={"rows": 6}),
    )

    sections = (("", (("name", 9), ("servings", 3), ("yield_grams", 6), ("group_code", 6), ("instructions", 12))),)

    def __init__(self, *args, groups=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["group_code"].choices = [("", _("Sem grupo"))] + [(item.code, item.name) for item in groups]
        self.fields["name"].widget.attrs["autocomplete"] = "off"

    @classmethod
    def initial_for(cls, recipe) -> dict:
        return {
            "name": recipe.name,
            "servings": recipe.servings,
            "yield_grams": recipe.yield_grams,
            "group_code": recipe.group_code,
            "instructions": recipe.instructions,
        }


class IngredientForm(forms.Form):
    """An ingredient found by the search, with its amount typed beside the search."""

    ref = forms.CharField(max_length=60)
    grams = forms.DecimalField(
        label=_("Quantidade (g)"),
        min_value=Decimal("0.001"),
        max_digits=9,
        decimal_places=3,
        localize=True,
        error_messages={"required": _("Informe a quantidade em gramas.")},
    )


def apply_service_errors(form: forms.Form, error: InvalidInput) -> None:
    """Put each field of the service error on the form field of the same name (``nutrients.<code>`` → ``<code>``)."""
    for key, messages in error.errors.items():
        name = key.split(".", 1)[1] if key.startswith("nutrients.") else key
        target = name if name in form.fields else None
        for message in messages:
            form.add_error(target, message)
