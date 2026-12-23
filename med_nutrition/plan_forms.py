"""Forms of the meal plan pages (#105): they only shape the input; the service validates and authorizes."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from decimal import Decimal
from typing import Any

from django import forms
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _

from applications.med_foods.service_api import FoodService, source_label
from skeleton.service_api import NotFound
from skeleton.web.form_widgets import ChoiceCards, show_when

from . import comparison
from .service_api import PlanItemInput

MACROS = (
    ("protein_g", _("Proteína (g)")),
    ("carbohydrate_g", _("Carboidrato (g)")),
    ("lipid_g", _("Lipídio (g)")),
)
START_LAST, START_TEMPLATE, START_BLANK = "last", "template", "blank"
TARGETS_LAST, TARGETS_TYPED = "last", "typed"


def _date_field(label: Any) -> forms.DateField:
    return forms.DateField(
        label=label, required=False, widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"})
    )


class TargetsMixin(forms.Form):
    """The energy and the macronutrients of the day, all optional."""

    target_kcal = forms.IntegerField(label=_("Energia (kcal)"), required=False, min_value=300, max_value=10000)
    protein_g = forms.IntegerField(label=MACROS[0][1], required=False, min_value=0, max_value=2000)
    carbohydrate_g = forms.IntegerField(label=MACROS[1][1], required=False, min_value=0, max_value=2000)
    lipid_g = forms.IntegerField(label=MACROS[2][1], required=False, min_value=0, max_value=2000)

    def macros(self) -> tuple[tuple[str, int], ...]:
        return tuple((name, self.cleaned_data[name]) for name, _label in MACROS if self.cleaned_data[name] is not None)


class TargetsForm(TargetsMixin):
    sections = (("", (("target_kcal", 6), ("protein_g", 6), ("carbohydrate_g", 6), ("lipid_g", 6))),)


class DatesMixin(forms.Form):
    def clean(self) -> dict[str, Any]:
        values = super().clean() or {}
        if values.get("starts_on") and values.get("ends_on") and values["ends_on"] < values["starts_on"]:
            self.add_error("ends_on", gettext("O fim vem depois do início."))
        return values


class DetailsForm(DatesMixin):
    title = forms.CharField(label=_("Nome do plano"), max_length=120, required=False)
    starts_on = _date_field(_("Início"))
    ends_on = _date_field(_("Fim"))
    patient_guidance = forms.CharField(
        label=_("Orientações ao paciente"),
        required=False,
        max_length=2000,
        widget=forms.Textarea(attrs={"rows": 3}),
        help_text=_("Vai na folha e no documento."),
    )
    internal_note = forms.CharField(
        label=_("Nota interna"),
        required=False,
        max_length=2000,
        widget=forms.Textarea(attrs={"rows": 2}),
        help_text=_("Nunca vai ao paciente."),
    )
    sections = (
        ("", (("title", 12), ("starts_on", 6), ("ends_on", 6), ("patient_guidance", 12), ("internal_note", 12))),
    )


class PlanNewForm(TargetsMixin, DatesMixin):
    """Where the plan starts from, the targets of the day and until when it goes, in one page.

    The choices come from the view, which read them; a choice that is not there is not offered."""

    start = forms.ChoiceField(label=_("Começar de"), widget=ChoiceCards)
    template_id = forms.ChoiceField(label=_("Modelo"), required=False)
    kind = forms.ChoiceField(
        label=_("Tipo de plano"),
        choices=(("calculated", _("Calculado")), ("free", _("Livre"))),
        widget=ChoiceCards(
            descriptions={
                "calculated": _("Alimentos com quantidade. O sistema soma a energia e os nutrientes."),
                "free": _("Um texto por refeição, sem cálculo."),
            }
        ),
        initial="calculated",
        required=False,
    )
    food_source = forms.ChoiceField(label=_("Tabela de alimentos"), required=False)
    targets_from = forms.ChoiceField(label=_("Metas do dia"), widget=ChoiceCards)
    title = forms.CharField(label=_("Nome do plano"), max_length=120, required=False)
    starts_on = _date_field(_("Início"))
    ends_on = _date_field(_("Fim"))
    training_phase = forms.UUIDField(required=False, widget=forms.HiddenInput)

    def __init__(
        self,
        *args: Any,
        starts: Iterable[tuple[str, Any, Any]] = (),
        templates: Iterable[tuple[str, str]] = (),
        targets: Iterable[tuple[str, Any, Any]] = (),
        sources: Iterable[tuple[str, str]] = (),
        source_help: str = "",
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self._cards("start", starts)
        self._cards("targets_from", targets)
        templates = tuple(templates)
        self.fields["template_id"].choices = [("", gettext("Escolha o modelo")), *templates]
        self.fields["food_source"].choices = [("", gettext("Todas as tabelas")), *sources]
        self.fields["food_source"].help_text = source_help
        show_when(self.fields["template_id"], "start", START_TEMPLATE)
        show_when(self.fields["kind"], "start", START_BLANK)
        show_when(self.fields["food_source"], "start", START_TEMPLATE, START_BLANK)
        typed = ("target_kcal", *(name for name, _label in MACROS))
        for name in typed:
            show_when(self.fields[name], "targets_from", TARGETS_TYPED)
        if not templates:
            del self.fields["template_id"]
        first = ["start", ("template_id", 6), "kind", ("food_source", 6)]
        self.sections = (
            ("", tuple(name for name in first if (name if isinstance(name, str) else name[0]) in self.fields)),
            ("", ("targets_from", *((name, 3) for name in typed))),
            (_("Vigência e nome"), (("starts_on", 3), ("ends_on", 3), ("title", 6))),
        )

    def _cards(self, name: str, options: Iterable[tuple[str, Any, Any]]) -> None:
        options = tuple(options)
        field = self.fields[name]
        field.choices = [(value, label) for value, label, _text in options]
        field.widget.descriptions = {value: text for value, _label, text in options if text}

    def clean(self) -> dict[str, Any]:
        values = super().clean() or {}
        if values.get("start") == START_TEMPLATE and not values.get("template_id"):
            self.add_error("template_id", gettext("Escolha o modelo."))
        return values


class PlanItemForm(forms.Form):
    """How much of the chosen food; the household measures come first, grams at the end."""

    food_ref = forms.CharField(widget=forms.HiddenInput, max_length=40)
    meal_id = forms.UUIDField(widget=forms.HiddenInput)
    quantity = forms.DecimalField(
        label=_("Quantidade"), min_value=Decimal("0.001"), max_value=Decimal(5000), decimal_places=3, localize=True
    )
    measure = forms.ChoiceField(label=_("Medida"), required=False)
    note = forms.CharField(label=_("Observação"), required=False, max_length=200)
    sections = (("", (("quantity", 4), ("measure", 8), ("note", 12))),)

    def __init__(self, *args: Any, measures: Iterable[Any] = (), **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        household = measure_choices(measures)
        self.fields["measure"].choices = [*household, ("", gettext("Gramas"))]
        if household:
            self.initial.setdefault("measure", household[0][0])
        self.fields["measure"].marked_required = True  # there is always one: at least "Gramas"
        self.fields["quantity"].widget.attrs.update({"autocomplete": "off", "inputmode": "decimal"})

    def item(self) -> PlanItemInput:
        values = self.cleaned_data
        return PlanItemInput(values["food_ref"], values["quantity"], values["measure"], values["note"])


def measure_choices(measures: Iterable[Any]) -> list[tuple[str, str]]:
    return [
        (
            "serving" if item.sysid is None else str(item.sysid),
            f"{item.label} ({comparison.quantity(item.grams, 'g')})",
        )
        for item in measures
    ]


class SearchForm(forms.Form):
    term = forms.CharField(label=_("Alimento"), max_length=100, min_length=2)


class TemplateSaveForm(forms.Form):
    """A plan saved as a template."""

    name = forms.CharField(label=_("Nome do modelo"), max_length=120)
    tags = forms.CharField(
        label=_("Etiquetas"), required=False, max_length=400, help_text=_("Separadas por vírgula, para achar depois.")
    )
    owner = forms.ChoiceField(
        label=_("Quem usa"),
        choices=(("clinic", _("Toda a clínica")), ("me", _("Só eu"))),
        widget=ChoiceCards,
        initial="clinic",
    )
    sections = (("", (("name", 12), ("tags", 12), "owner")),)

    def tag_list(self) -> tuple[str, ...]:
        return split_tags(self.cleaned_data["tags"])


def split_tags(value: str) -> tuple[str, ...]:
    return tuple(tag.strip() for tag in value.split(",") if tag.strip())


class DeliverForm(forms.Form):
    channel = forms.ChoiceField(
        label=_("Como entregar"),
        choices=(("portal", _("Enviar pelo portal")), ("print", _("Imprimir"))),
        widget=ChoiceCards(
            descriptions={
                "portal": _("O plano vira documento do prontuário. Quem tem acesso ao portal abre no celular."),
                "print": _("Abre a folha para imprimir e registra que foi entregue."),
            },
            icons={"portal": "envelope", "print": "printer"},
        ),
        initial="portal",
    )
    confirm_allergies = forms.BooleanField(
        label=_("Conferi: o plano cita uma alergia do paciente e pode ser entregue assim."), required=False
    )

    def __init__(self, *args: Any, ask_allergies: bool = False, author: bool = True, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        if not ask_allergies:
            del self.fields["confirm_allergies"]
        if not author:
            # Only the author issues the document; whoever reads the plan may still hand over the sheet.
            self.fields["channel"].choices = [("print", _("Imprimir"))]
            self.initial["channel"] = "print"


def current_sources(actor: Any) -> list[tuple[str, str]]:
    """The food tables in use, by the name and version printed on them; none for who does not read the library."""
    try:
        found = FoodService().sources(actor=actor)
    except NotFound:
        return []
    return [(item.code, source_label(item.code, item.version)) for item in found]


def apply_errors(form: forms.Form, errors: Mapping[str, Iterable[str]]) -> None:
    for key, problems in errors.items():
        for problem in problems:
            form.add_error(key if key in form.fields else None, problem)
