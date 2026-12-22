"""Registering a food the library does not have, from the page that needs it (#104).

A short form copied from a label, per serving. Shared: a view that searched a food builds ``QuickFoodForm``,
calls ``register`` and includes ``med_nutrition/_quick_food.html``. The food goes to the clinic's library
through ``FoodService``, which decides who may write there; the full form stays in "Alimentos".
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from django import forms
from django.utils.translation import gettext_lazy as _

from applications.med_foods.service_api import CustomFoodInput, FoodService, per_100g

NUTRIENTS = (
    ("energy_kcal", _("Energia (kcal)"), True),
    ("protein_g", _("Proteína (g)"), False),
    ("carbohydrate_g", _("Carboidrato (g)"), False),
    ("lipid_g", _("Lipídio (g)"), False),
)


class QuickFoodForm(forms.Form):
    """What a label shows for one serving; a nutrient left empty stays unknown, never zero."""

    new_name = forms.CharField(label=_("Nome"), max_length=200)
    new_serving_grams = forms.DecimalField(
        label=_("Tamanho da porção (g ou ml)"),
        min_value=Decimal("0.1"),
        max_value=Decimal(5000),
        decimal_places=3,
        localize=True,
    )
    new_serving_label = forms.CharField(label=_("Medida caseira"), max_length=120, required=False)
    new_servings = forms.DecimalField(
        label=_("Porções consumidas"),
        min_value=Decimal("0.01"),
        max_value=Decimal(100),
        decimal_places=2,
        initial=1,
        localize=True,
    )

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        for code, label, required in NUTRIENTS:
            self.fields[f"new_{code}"] = forms.DecimalField(
                label=label, required=required, min_value=0, max_value=5000, decimal_places=3, localize=True
            )
        for name in ("new_name", "new_serving_label"):
            self.fields[name].widget.attrs["autocomplete"] = "off"
        self.sections = (
            (
                "",
                (
                    ("new_name", 12),
                    ("new_serving_grams", 4),
                    ("new_serving_label", 4),
                    ("new_servings", 4),
                    *((f"new_{code}", 3) for code, _label, _required in NUTRIENTS),
                ),
            ),
        )

    def register(self, actor: Any) -> Any:
        """The food of the clinic, per 100 g as the library keeps it; ``InvalidInput`` and ``Forbidden`` come
        from the service."""
        values = self.cleaned_data
        label = {
            code: values[f"new_{code}"] for code, _label, _required in NUTRIENTS if values[f"new_{code}"] is not None
        }
        hundred = per_100g(label, values["new_serving_grams"])
        return FoodService().create_custom_food(
            actor=actor,
            data=CustomFoodInput(
                name=values["new_name"],
                serving_grams=values["new_serving_grams"],
                serving_label=values["new_serving_label"],
                nutrients=tuple((code, value.quantize(Decimal("0.001"))) for code, value in hundred.items()),
                label_source="label",
            ),
        )

    def apply_errors(self, errors: dict[str, list[str]]) -> None:
        for key, problems in errors.items():
            name = "new_" + key.rsplit(".", 1)[-1]
            for problem in problems:
                self.add_error(name if name in self.fields else None, problem)
