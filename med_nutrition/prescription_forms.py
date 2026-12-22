"""Forms of the supplement catalog and of the prescriptions (#105): one block for an item, whatever it is.

They only shape the input. What the person may not prescribe never comes as a choice, and the service checks
the council scope again."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from decimal import Decimal
from typing import Any

from django import forms
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _

from skeleton.web.form_widgets import ChoiceCards, show_when

from .models import PrescriptionTemplate
from .prescriptions import dose_text
from .service_api import PrescriptionItemInput, ProductInput

FORMULA_ROWS = 4
PRODUCT, FORMULA = "product", "formula"


def ingredients_text(formula: Iterable[tuple[str, Decimal, str]], names: Mapping[str, str], unit_label: str) -> str:
    """The ingredients of one unit as a line: ``Vitamina D 25 mcg (1.000 UI) por cápsula``."""
    parts = [f"{names.get(code, code)} {dose_text(code, amount, unit)}" for code, amount, unit in formula]
    if not parts:
        return ""
    return gettext("%(ingredients)s por %(unit)s") % {"ingredients": ", ".join(parts), "unit": unit_label}


class FormulaMixin(forms.Form):
    """Up to ``FORMULA_ROWS`` ingredients, each with its amount in the unit of the catalog."""

    def add_formula_rows(self, ingredients: Iterable[Any], formula: Iterable[tuple[str, Decimal, str]] = ()) -> None:
        ingredients = sorted(ingredients, key=lambda item: item.name)
        self.units = {item.code: item.unit for item in ingredients}
        choices = [("", gettext("Escolha")), *((item.code, f"{item.name} ({item.unit})") for item in ingredients)]
        formula = tuple(formula)
        for index in range(FORMULA_ROWS):
            code, amount = formula[index][:2] if index < len(formula) else ("", None)
            self.fields[f"ingredient_{index}"] = forms.ChoiceField(
                label=_("Ingrediente %(number)s") % {"number": index + 1},
                choices=choices,
                required=False,
                initial=code,
            )
            self.fields[f"amount_{index}"] = forms.DecimalField(
                label=_("Dose por unidade"),
                required=False,
                min_value=Decimal("0.001"),
                max_value=Decimal(1000000),
                decimal_places=3,
                localize=True,
                initial=amount,
            )

    @staticmethod
    def formula_names() -> tuple[tuple[str, int], ...]:
        return tuple(
            (f"{name}_{index}", span)
            for index in range(FORMULA_ROWS)
            for name, span in (("ingredient", 8), ("amount", 4))
        )

    def formula(self) -> tuple[tuple[str, Decimal, str], ...]:
        values = self.cleaned_data
        return tuple(
            (values[f"ingredient_{index}"], values[f"amount_{index}"], self.units[values[f"ingredient_{index}"]])
            for index in range(FORMULA_ROWS)
            if values.get(f"ingredient_{index}") and values.get(f"amount_{index}")
        )

    def check_formula(self, values: dict[str, Any]) -> None:
        for index in range(FORMULA_ROWS):
            code, amount = values.get(f"ingredient_{index}"), values.get(f"amount_{index}")
            if code and not amount and f"amount_{index}" not in self.errors:
                self.add_error(f"amount_{index}", gettext("Informe a dose."))
            if amount and not code:
                self.add_error(f"ingredient_{index}", gettext("Escolha o ingrediente."))


class ItemForm(FormulaMixin):
    """An item of the draft: a product of the catalog or a compounded formula, and how it is taken.

    With ``item`` it corrects one that is there: the product, or the name and the ingredients of the formula, come
    filled in, and the kind does not change."""

    what = forms.ChoiceField(
        label=_("O que incluir"),
        choices=((PRODUCT, _("Produto")), (FORMULA, _("Fórmula manipulada"))),
        widget=ChoiceCards(
            descriptions={PRODUCT: _("Do catálogo da clínica."), FORMULA: _("Você descreve os ingredientes.")}
        ),
    )
    product_id = forms.ChoiceField(label=_("Produto"), required=False)
    display_name = forms.CharField(label=_("Nome da fórmula"), max_length=160, required=False)
    category = forms.ChoiceField(label=_("Categoria"), required=False)
    unit_label = forms.CharField(label=_("Unidade"), max_length=40, required=False, initial=_("cápsula"))
    route = forms.CharField(label=_("Via"), max_length=40, required=False, initial=_("oral"))
    quantity = forms.DecimalField(
        label=_("Quantidade por vez"),
        min_value=Decimal("0.001"),
        max_value=Decimal(1000),
        decimal_places=3,
        initial=1,
        localize=True,
    )
    times_per_day = forms.IntegerField(label=_("Vezes ao dia"), min_value=1, max_value=12, initial=1)
    duration_days = forms.IntegerField(label=_("Dias"), min_value=1, max_value=365, required=False)
    instructions = forms.CharField(label=_("Orientação do item"), max_length=500, required=False)

    def __init__(
        self,
        *args: Any,
        products: Iterable[Any],
        ingredients: Iterable[Any],
        categories: Iterable[tuple[str, str]],
        names: Mapping[str, str],
        item: Any = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.item = item
        self.add_formula_rows(ingredients, item.formula if item is not None and not item.product_ref else ())
        choices = [
            (
                str(row.sysid),
                ", ".join(filter(None, (row.name, ingredients_text(row.ingredients, names, row.unit_label)))),
            )
            for row in products
        ]
        self.fields["product_id"].choices = choices
        self.fields["category"].choices = [("", gettext("Escolha")), *categories]
        kinds = [kind for kind, offered in ((PRODUCT, choices), (FORMULA, self.units and categories)) if offered]
        if item is not None:
            kind = PRODUCT if item.product_ref else FORMULA
            kinds = [kind]
            for name in ("display_name", "category", "unit_label", "route", "quantity", "times_per_day"):
                self.initial.setdefault(name, getattr(item, name))
            self.initial["quantity"] = Decimal(f"{self.initial['quantity'].normalize():f}")
            self.initial.setdefault("duration_days", item.duration_days)
            self.initial.setdefault("instructions", item.instructions)
            if kind == PRODUCT:
                self.fields["product_id"].choices = [(item.product_ref, item.display_name)]
        self.kinds = kinds
        what = self.fields["what"]
        what.choices = [choice for choice in what.choices if choice[0] in kinds]
        what.initial = kinds[0] if kinds else None
        groups: list[Any] = [("", ("what",))]
        if len(kinds) < 2:  # nothing to choose: the fields of the only kind, without the cards
            what.required, what.widget = False, forms.HiddenInput()
        formula = (("display_name", 12), ("category", 6), ("unit_label", 3), ("route", 3), *self.formula_names())
        if PRODUCT in kinds:
            show_when(self.fields["product_id"], "what", PRODUCT)
            groups.append(("", (("product_id", 12),)))
        else:
            del self.fields["product_id"]
        if FORMULA in kinds:
            groups.append(("", formula, {"show_when": f"what={FORMULA}"}) if len(kinds) == 2 else ("", formula))
        else:
            for name, _span in formula:
                del self.fields[name]
        groups.append(("", (("quantity", 4), ("times_per_day", 4), ("duration_days", 4), ("instructions", 12))))
        for name in ("product_id", "display_name", "category"):
            if name in self.fields:  # needed for the kind that shows it, checked in ``clean``
                self.fields[name].marked_required = True
        self.sections = tuple(groups)

    @property
    def chosen(self) -> str:
        return self.cleaned_data.get("what") or (self.kinds[0] if self.kinds else "")

    def clean(self) -> dict[str, Any]:
        values = super().clean() or {}
        chosen = values.get("what") or (self.kinds[0] if self.kinds else "")
        if chosen == PRODUCT and not values.get("product_id"):
            self.add_error("product_id", gettext("Escolha o produto."))
        if chosen == FORMULA:
            self.check_formula(values)
            for name, text in (
                ("display_name", gettext("Dê um nome à fórmula.")),
                ("category", gettext("Escolha a categoria.")),
            ):
                if not values.get(name) and name not in self.errors:
                    self.add_error(name, text)
        return values

    def data_input(self) -> PrescriptionItemInput:
        values = self.cleaned_data
        posology = {name: values[name] for name in ("quantity", "times_per_day", "duration_days", "instructions")}
        if self.chosen == PRODUCT:
            from uuid import UUID

            return PrescriptionItemInput(product_id=UUID(values["product_id"]), **posology)
        return PrescriptionItemInput(
            category=values["category"],
            display_name=values["display_name"],
            formula=self.formula(),
            unit_label=values["unit_label"],
            route=values["route"],
            **posology,
        )


class GuidanceForm(forms.Form):
    patient_guidance = forms.CharField(
        label=_("Orientações"),
        required=False,
        max_length=2000,
        widget=forms.Textarea(attrs={"rows": 3}),
        help_text=_("Sai na folha e no documento."),
    )


class PrescriptionTemplateForm(forms.Form):
    """A prescription saved as a template by protocol."""

    name = forms.CharField(label=_("Nome do modelo"), max_length=120)
    protocol = forms.ChoiceField(label=_("Protocolo"), choices=PrescriptionTemplate.Protocol.choices, initial="other")
    owner = forms.ChoiceField(
        label=_("Quem usa"),
        choices=(("clinic", _("Toda a clínica")), ("me", _("Só eu"))),
        widget=ChoiceCards,
        initial="clinic",
    )
    sections = (("", (("name", 8), ("protocol", 4), "owner")),)


class ProductForm(FormulaMixin):
    kind = forms.ChoiceField(
        label=_("Tipo"),
        choices=(("commercial", _("Produto")), ("compounded", _("Fórmula manipulada"))),
        widget=ChoiceCards(
            descriptions={"commercial": _("Comprado pronto."), "compounded": _("Feita na farmácia de manipulação.")}
        ),
        initial="commercial",
    )
    name = forms.CharField(label=_("Nome"), max_length=160)
    category = forms.ChoiceField(label=_("Categoria"))
    unit_label = forms.CharField(label=_("Unidade"), max_length=40, initial=_("cápsula"))
    default_route = forms.CharField(label=_("Via"), max_length=40, initial=_("oral"))

    def __init__(
        self, *args: Any, ingredients: Iterable[Any], categories: Iterable[tuple[str, str]], **kwargs: Any
    ) -> None:
        super().__init__(*args, **kwargs)
        self.fields["category"].choices = [("", gettext("Escolha")), *categories]
        self.add_formula_rows(ingredients)
        self.sections = (
            ("", ("kind", ("name", 12), ("category", 6), ("unit_label", 3), ("default_route", 3))),
            (_("O que há em uma unidade"), self.formula_names()),
        )

    def clean(self) -> dict[str, Any]:
        values = super().clean() or {}
        self.check_formula(values)
        return values

    def data_input(self) -> ProductInput:
        values = self.cleaned_data
        return ProductInput(
            name=values["name"],
            kind=values["kind"],
            category=values["category"],
            ingredients=self.formula(),
            unit_label=values["unit_label"],
            default_route=values["default_route"],
        )
