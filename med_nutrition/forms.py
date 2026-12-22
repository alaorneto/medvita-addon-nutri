"""Forms of the clinical nutrition pages: they only shape the input; the service validates and authorizes."""

from __future__ import annotations

from django import forms
from django.utils.translation import gettext_lazy as _

from skeleton.service_api import InvalidInput

from .models import DietaryPattern, Restriction, ScopeKind


class SetupForm(forms.Form):
    member_groups = forms.MultipleChoiceField(
        label=_("Grupos com acesso"),
        required=False,
        widget=forms.CheckboxSelectMultiple,
        help_text=_("A recepção não precisa deste acesso."),
    )

    # The clinical profiles come checked: the reception and the finance never use the module.
    profile_defaults = {
        "member_groups": (
            "med_nutrition.nutritionist",
            "med_nutrition.nutrologist",
            "med_patients.health_professional",
            "med_patients.physician",
        )
    }

    def __init__(self, *args, groups=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["member_groups"].choices = [(str(group.sysid), group.name) for group in groups]


class ScopeItemForm(forms.Form):
    """An item of the clinic for the nutritionist's list (#89); the service checks each field again."""

    kind = forms.ChoiceField(
        label=_("Tipo"),
        choices=[
            (kind.value, kind.label)
            for kind in (ScopeKind.SUPPLEMENT_CATEGORY, ScopeKind.INGREDIENT, ScopeKind.PHYTOTHERAPIC)
        ],
        initial=ScopeKind.INGREDIENT.value,
    )
    label = forms.CharField(label=_("Nome"), max_length=200)
    category = forms.ChoiceField(label=_("Categoria"), required=False, help_text=_("Para ingrediente ou fitoterápico."))
    unit = forms.ChoiceField(label=_("Unidade"), required=False, help_text=_("Para ingrediente ou fitoterápico."))
    daily_min = forms.CharField(label=_("Mínimo por dia"), required=False, max_length=20)
    daily_max = forms.CharField(
        label=_("Máximo por dia"),
        required=False,
        max_length=20,
        help_text=_("A dose fora da faixa gera um alerta na prescrição."),
    )
    reference = forms.CharField(label=_("Referência"), required=False, max_length=300)

    sections = (
        (
            "",
            (
                ("kind", 4),
                ("label", 8),
                ("category", 6),
                ("unit", 6),
                ("daily_min", 4),
                ("daily_max", 4),
                ("reference", 4),
            ),
        ),
    )

    def __init__(self, *args, categories=(), units=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].choices = [("", _("Escolha")), *categories]
        self.fields["unit"].choices = [("", _("Escolha")), *((unit, unit) for unit in units)]
        for name in ("label", "daily_min", "daily_max", "reference"):
            self.fields[name].widget.attrs["autocomplete"] = "off"
        for name in ("daily_min", "daily_max"):
            self.fields[name].widget.attrs["inputmode"] = "decimal"


class ProfileForm(forms.Form):
    """The nutrition profile, in the order of the conversation: what the person wants, then how the person eats."""

    goal = forms.CharField(
        label=_("Objetivo"), required=False, max_length=2000, widget=forms.Textarea(attrs={"rows": 2})
    )
    target_weight_kg = forms.DecimalField(
        label=_("Peso desejado (kg)"),
        required=False,
        decimal_places=1,
        localize=True,
    )
    dietary_pattern = forms.ChoiceField(label=_("Padrão alimentar"), choices=DietaryPattern.choices)
    restrictions = forms.MultipleChoiceField(
        label=_("Restrições"),
        choices=Restriction.choices,
        required=False,
        widget=forms.CheckboxSelectMultiple,
        help_text=_("Lactose e glúten geram aviso no plano. Alergia fica no prontuário."),
    )
    intolerances = forms.CharField(
        label=_("Intolerâncias"),
        required=False,
        max_length=2000,
        widget=forms.Textarea(attrs={"rows": 2}),
        help_text=_("O plano avisa quando reconhece o alimento pelo nome."),
    )
    preferences = forms.CharField(
        label=_("Preferências e aversões"), required=False, max_length=2000, widget=forms.Textarea(attrs={"rows": 2})
    )

    sections = (
        (_("Objetivo"), (("goal", 8), ("target_weight_kg", 4))),
        (_("Alimentação"), ("dietary_pattern", "restrictions", ("intolerances", 6), ("preferences", 6))),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ("intolerances", "preferences", "goal", "target_weight_kg"):
            self.fields[name].widget.attrs["autocomplete"] = "off"


def apply_service_errors(form: forms.Form, error: InvalidInput) -> None:
    """Put each field of the service error on the form field of the same name; the rest on top."""
    for key, messages in error.errors.items():
        target = key if key in form.fields else None
        for message in messages:
            form.add_error(target, message)
