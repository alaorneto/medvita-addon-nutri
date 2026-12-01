"""Forms of the clinical nutrition pages: they only shape the input; the service validates and authorizes."""

from __future__ import annotations

from django import forms
from django.utils.translation import gettext_lazy as _

from skeleton.service_api import InvalidInput

from .models import DietaryPattern, Restriction


class SetupForm(forms.Form):
    member_groups = forms.MultipleChoiceField(
        label=_("Grupos que usam a nutrição clínica"),
        required=False,
        widget=forms.CheckboxSelectMultiple,
        help_text=_(
            "Quem está nesses grupos registra avaliações, inquéritos e planos dos pacientes cujos prontuários lê."
        ),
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


class ProfileForm(forms.Form):
    dietary_pattern = forms.ChoiceField(label=_("Padrão alimentar"), choices=DietaryPattern.choices)
    restrictions = forms.MultipleChoiceField(
        label=_("Restrições"),
        choices=Restriction.choices,
        required=False,
        widget=forms.CheckboxSelectMultiple,
        help_text=_("Alergias ficam na lista de alergias do prontuário."),
    )
    intolerances = forms.CharField(
        label=_("Intolerâncias"), required=False, max_length=2000, widget=forms.Textarea(attrs={"rows": 2})
    )
    preferences = forms.CharField(
        label=_("Preferências e aversões"), required=False, max_length=2000, widget=forms.Textarea(attrs={"rows": 2})
    )
    goal = forms.CharField(
        label=_("Objetivo"), required=False, max_length=2000, widget=forms.Textarea(attrs={"rows": 2})
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ("intolerances", "preferences", "goal"):
            self.fields[name].widget.attrs["autocomplete"] = "off"


def apply_service_errors(form: forms.Form, error: InvalidInput) -> None:
    """Put each field of the service error on the form field of the same name; the rest on top."""
    for key, messages in error.errors.items():
        target = key if key in form.fields else None
        for message in messages:
            form.add_error(target, message)
