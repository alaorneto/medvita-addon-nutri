"""Training periodization (RF-34, #95): the periodizations of a chart, the phases with the professional's targets,
and the way to a new plan or prescription from a phase. The address carries only ``sysid``."""

from __future__ import annotations

from uuid import UUID, uuid4

from django import forms
from django.contrib import messages
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound
from skeleton.web.views import tenant_page

from .models import TrainingPhase
from .service_api import PeriodizationService, PhaseInput


class PeriodizationForm(forms.Form):
    title = forms.CharField(label=_("Título"), max_length=120, help_text=_("A modalidade e o objetivo do ciclo."))
    notes = forms.CharField(label=_("Notas"), required=False, max_length=4000, widget=forms.Textarea(attrs={"rows": 3}))


class PhaseForm(forms.Form):
    label = forms.CharField(label=_("Fase"), max_length=80)
    kind = forms.ChoiceField(label=_("Tipo"), choices=TrainingPhase.Kind.choices)
    starts_on = forms.DateField(label=_("Início"), widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}))
    ends_on = forms.DateField(label=_("Fim"), widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}))
    target_kcal = forms.IntegerField(
        label=_("Meta energética (kcal/dia)"), required=False, min_value=300, max_value=10000
    )
    protein_g_per_kg = forms.DecimalField(
        label=_("Proteína (g/kg/dia)"), required=False, min_value=0, max_digits=4, decimal_places=2, localize=True
    )
    carbohydrate_g_per_kg = forms.DecimalField(
        label=_("Carboidrato (g/kg/dia)"), required=False, min_value=0, max_digits=4, decimal_places=2, localize=True
    )
    lipid_g_per_kg = forms.DecimalField(
        label=_("Lipídio (g/kg/dia)"), required=False, min_value=0, max_digits=4, decimal_places=2, localize=True
    )
    notes = forms.CharField(label=_("Notas"), required=False, max_length=500)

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
@tenant_page()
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
        rows = service.periodizations(actor=request.user, chart_id=chart_id)
    except NotFound:
        raise Http404 from None
    return render(
        request,
        "med_nutrition/periodizations.html",
        {"organization_id": organization_id, "chart_id": chart_id, "rows": rows, "form": form},
        status=status,
    )


@never_cache
@tenant_page()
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
    kinds = dict(TrainingPhase.Kind.choices)
    phases = [{"phase": phase, "kind": kinds.get(phase.kind, phase.kind)} for phase in info.phases]
    return render(
        request,
        "med_nutrition/periodization.html",
        {"organization_id": organization_id, "info": info, "phases": phases, "form": form},
        status=status,
    )


@never_cache
@require_POST
@tenant_page()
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


@never_cache
@require_POST
@tenant_page()
def periodization_active(request: HttpRequest, organization_id: UUID, periodization_id: UUID) -> HttpResponse:
    try:
        with transaction.atomic():
            PeriodizationService().set_active(
                actor=request.user,
                periodization_id=periodization_id,
                active=request.POST.get("active") == "1",
                expected_revision=_revision(request),
            )
    except NotFound:
        raise Http404 from None
    except (Conflict, Forbidden, InvalidInput):
        messages.error(request, gettext("A periodização mudou. Recarregue a página e repita."))
    return redirect("med_nutrition:periodization", organization_id, periodization_id)
