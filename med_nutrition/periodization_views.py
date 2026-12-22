"""Training periodization (RF-34, #95): the periodizations of a chart, the phases with the professional's targets,
and the way to a new plan or prescription from a phase. The address carries only ``sysid``."""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

from django import forms
from django.contrib import messages
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from applications.med_patients.service_api import clinic_page, clinic_today
from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound
from skeleton.web.confirm import Confirmation, confirmation_step

from . import comparison
from .assessment_views import _date
from .clinical_page import chart_writable, frame
from .models import TrainingPhase
from .service_api import AssessmentService, PeriodizationService, PhaseInput
from .situation import phases as phases_now


class PeriodizationForm(forms.Form):
    title = forms.CharField(label=_("Nome"), max_length=120, help_text=_("A modalidade e o objetivo do ciclo."))
    notes = forms.CharField(label=_("Notas"), required=False, max_length=4000, widget=forms.Textarea(attrs={"rows": 3}))


class PhaseForm(forms.Form):
    label = forms.CharField(label=_("Fase"), max_length=80)
    kind = forms.ChoiceField(label=_("Tipo"), choices=TrainingPhase.Kind.choices)
    starts_on = forms.DateField(label=_("Início"), widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}))
    ends_on = forms.DateField(label=_("Fim"), widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}))
    target_kcal = forms.IntegerField(label=_("Energia (kcal)"), required=False, min_value=300, max_value=10000)
    protein_g_per_kg = forms.DecimalField(
        label=_("Proteína (g/kg)"), required=False, min_value=0, max_digits=4, decimal_places=2, localize=True
    )
    carbohydrate_g_per_kg = forms.DecimalField(
        label=_("Carboidrato (g/kg)"), required=False, min_value=0, max_digits=4, decimal_places=2, localize=True
    )
    lipid_g_per_kg = forms.DecimalField(
        label=_("Lipídio (g/kg)"), required=False, min_value=0, max_digits=4, decimal_places=2, localize=True
    )
    notes = forms.CharField(label=_("Notas"), required=False, max_length=500)
    sections = (
        (
            "",
            (
                ("label", 8),
                ("kind", 4),
                ("starts_on", 6),
                ("ends_on", 6),
                ("target_kcal", 6),
                ("protein_g_per_kg", 6),
                ("carbohydrate_g_per_kg", 6),
                ("lipid_g_per_kg", 6),
                ("notes", 12),
            ),
        ),
    )

    def clean(self) -> dict[str, Any]:
        values = super().clean() or {}
        if values.get("starts_on") and values.get("ends_on") and values["ends_on"] < values["starts_on"]:
            self.add_error("ends_on", gettext("O fim vem depois do início."))
        return values

    def data_input(self) -> PhaseInput:
        values = self.cleaned_data
        return PhaseInput(
            label=values["label"],
            kind=values["kind"],
            starts_on=values["starts_on"],
            ends_on=values["ends_on"],
            target_kcal=values["target_kcal"],
            protein_g_per_kg=values["protein_g_per_kg"],
            carbohydrate_g_per_kg=values["carbohydrate_g_per_kg"],
            lipid_g_per_kg=values["lipid_g_per_kg"],
            notes=values["notes"],
        )


def _revision(request: HttpRequest) -> int:
    try:
        return int(request.POST.get("revision", "0") or 0)
    except ValueError:
        return 0


def _errors(form: forms.Form, error: InvalidInput) -> None:
    for field, problems in error.errors.items():
        for problem in problems:
            form.add_error(field if field in form.fields else None, problem)


@never_cache
@clinic_page()
def periodizations(request: HttpRequest, organization_id: UUID, chart_id: UUID) -> HttpResponse:
    service = PeriodizationService()
    form = PeriodizationForm(request.POST or None)
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            try:
                with transaction.atomic():
                    info = service.create(
                        actor=request.user,
                        chart_id=chart_id,
                        title=form.cleaned_data["title"],
                        notes=form.cleaned_data["notes"],
                        idempotency_key=uuid4().hex,
                    )
            except NotFound:
                raise Http404 from None
            except Forbidden:
                form.add_error(None, gettext("Você não pode registrar neste prontuário."))
            except InvalidInput as error:
                _errors(form, error)
            else:
                return redirect("med_nutrition:periodization", organization_id, info.sysid)
    try:
        writable, patient_id = chart_writable(request, chart_id)
        found = service.periodizations(actor=request.user, chart_id=chart_id)
    except NotFound:
        raise Http404 from None
    return render(
        request,
        "med_nutrition/periodizations.html",
        {
            **frame(
                request,
                organization_id,
                patient_id=patient_id,
                chart_id=chart_id,
                title=gettext("Periodização do treino"),
            ),
            "rows": [
                {
                    "item": item,
                    "since": min((phase.starts_on for phase in item.phases), default=None),
                    "until": max((phase.ends_on for phase in item.phases), default=None),
                    "current": next((phase for phase in item.phases if phase.current), None)
                    if item.is_active
                    else None,
                }
                for item in found
            ],
            "writable": writable,
            "form": form,
        },
        status=status,
    )


@never_cache
@clinic_page()
def periodization(request: HttpRequest, organization_id: UUID, periodization_id: UUID) -> HttpResponse:
    service = PeriodizationService()
    try:
        info = service.periodization(actor=request.user, periodization_id=periodization_id)
    except NotFound:
        raise Http404 from None
    form = PhaseForm(request.POST or None)
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            try:
                with transaction.atomic():
                    service.add_phase(
                        actor=request.user,
                        periodization_id=periodization_id,
                        data=form.data_input(),
                        expected_revision=_revision(request),
                    )
            except (NotFound, Forbidden):
                raise Http404 from None
            except InvalidInput as error:
                _errors(form, error)
            except Conflict as error:
                messages.error(
                    request,
                    str(error) if error.code == "too_many" else gettext("A periodização mudou. Confira e repita."),
                )
                return redirect("med_nutrition:periodization", organization_id, periodization_id)
            else:
                messages.success(request, gettext("Fase incluída."))
                return redirect("med_nutrition:periodization", organization_id, periodization_id)
    today = clinic_today(actor=request.user)
    current, following = phases_now((info,), today)
    if following is None and info.is_active:
        later = [phase for phase in info.phases if phase.starts_on > today]
        following = min(later, key=lambda phase: phase.starts_on, default=None)
    return render(
        request,
        "med_nutrition/periodization.html",
        {
            **frame(
                request,
                organization_id,
                patient_id=info.patient_id,
                chart_id=info.chart_id,
                title=info.title,
                parents=(
                    (
                        gettext("Periodização do treino"),
                        reverse("med_nutrition:periodizations", args=(organization_id, info.chart_id)),
                    ),
                ),
            ),
            "info": info,
            "situation": _situation(current, following) if info.is_active else "",
            "current": current,
            "phases": _phase_rows(info, current, today),
            "weight": _weight(request, info.chart_id),
            "form": form,
        },
        status=status,
    )


def _situation(current: Any, following: Any) -> str:
    """Where the cycle is now and what comes next, in one or two sentences."""
    parts = []
    if current is not None:
        parts.append(gettext("Fase %(name)s até %(day)s.") % {"name": current.label, "day": _date(current.ends_on)})
    if following is not None:
        parts.append(
            gettext("A próxima, %(name)s, começa em %(day)s.")
            % {"name": following.label, "day": _date(following.starts_on)}
        )
    return " ".join(parts)


def _phase_rows(info: Any, current: Any, today: Any) -> list[dict[str, Any]]:
    kinds = dict(TrainingPhase.Kind.choices)
    rows = []
    for phase in info.phases:
        state = "next" if phase.starts_on > today else "past"
        if current is not None and phase.sysid == current.sysid:
            state = "current"
        rows.append(
            {
                "phase": phase,
                "kind": kinds.get(phase.kind, phase.kind),
                "state": state if info.is_active else "past",
                "kcal": comparison.quantity(phase.target_kcal, "kcal") if phase.target_kcal else "—",
                "macros": [
                    comparison.quantity(value, "g/kg") if value is not None else "—"
                    for value in (phase.protein_g_per_kg, phase.carbohydrate_g_per_kg, phase.lipid_g_per_kg)
                ],
            }
        )
    return rows


def _weight(request: HttpRequest, chart_id: UUID) -> str:
    """The weight that turns g/kg into grams: the one of the newest finalized assessment that has it."""
    rows = AssessmentService().assessments(actor=request.user, chart_id=chart_id)
    weighed = [item for item in rows if item.status == "final" and item.weight_kg is not None]
    if not weighed:
        return ""
    return comparison.quantity(max(weighed, key=lambda item: item.assessed_at).weight_kg, "kg")


@never_cache
@require_POST
@clinic_page()
def phase_remove(request: HttpRequest, organization_id: UUID, periodization_id: UUID, phase_id: UUID) -> HttpResponse:
    try:
        with transaction.atomic():
            PeriodizationService().remove_phase(
                actor=request.user,
                periodization_id=periodization_id,
                phase_id=phase_id,
                expected_revision=_revision(request),
            )
    except NotFound:
        raise Http404 from None
    except (Conflict, Forbidden, InvalidInput):
        messages.error(request, gettext("A fase não pôde ser retirada. Recarregue a página e repita."))
    else:
        messages.success(request, gettext("Fase retirada."))
    return redirect("med_nutrition:periodization", organization_id, periodization_id)


def _describe_active(request: HttpRequest, organization_id: UUID, periodization_id: UUID) -> Confirmation:
    try:
        info = PeriodizationService().periodization(actor=request.user, periodization_id=periodization_id)
    except NotFound:
        raise Http404 from None
    return Confirmation(
        title=gettext("Encerrar a periodização"),
        message=gettext("Os planos feitos a partir das fases continuam como estão."),
        submit_label=gettext("Encerrar periodização"),
        cancel_url=reverse("med_nutrition:periodization", args=(organization_id, periodization_id)),
        hidden={"revision": info.revision, "active": "0"},
        consequences=(
            gettext("Nenhuma fase conta mais como vigente."),
            gettext("Você pode reabrir quando quiser."),
        ),
        reversible=True,
    )


@never_cache
@clinic_page()
@confirmation_step(_describe_active)
def periodization_active(request: HttpRequest, organization_id: UUID, periodization_id: UUID) -> HttpResponse:
    active = request.POST.get("active") == "1"
    try:
        with transaction.atomic():
            PeriodizationService().set_active(
                actor=request.user,
                periodization_id=periodization_id,
                active=active,
                expected_revision=_revision(request),
            )
    except NotFound:
        raise Http404 from None
    except (Conflict, Forbidden, InvalidInput):
        messages.error(request, gettext("A periodização mudou. Recarregue a página e repita."))
    else:
        messages.success(request, gettext("Periodização reaberta.") if active else gettext("Periodização encerrada."))
    return redirect("med_nutrition:periodization", organization_id, periodization_id)
