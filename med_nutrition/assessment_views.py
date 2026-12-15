"""Pages of the nutrition assessment (#23) and its charts (#24): every read and write goes through the services.

Clinical pages answer ``Cache-Control: no-store``, never carry the patient's name in the title or the URL,
and record the clinical read in the chart's trail (the service does). Finalizing goes through a
confirmation page; the entries from the appointment and from the draft encounter are POST with CSRF.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any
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

from .calc import growth
from .calc.anthropometry import ADULT_CLASSES, MEASURES
from .service_api import AssessmentService

GROUPS = (
    (_("Peso e estatura"), ("weight_kg", "height_cm")),
    (_("Circunferências"), ("waist_cm", "hip_cm", "arm_cm", "calf_cm", "neck_cm", "head_cm")),
    (
        _("Dobras cutâneas"),
        tuple(code for code in MEASURES if code.startswith("skinfold_")),
    ),
    (_("Diâmetros ósseos"), tuple(code for code in MEASURES if code.startswith("diameter_"))),
)


class MeasuresForm(forms.Form):
    sections = tuple((title, codes) for title, codes in GROUPS)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for code, (label, unit, low, high) in MEASURES.items():
            self.fields[code] = forms.DecimalField(
                label=f"{label} ({unit})",
                required=False,
                min_value=low,
                max_value=high,
                decimal_places=2,
                localize=True,
            )
            self.fields[code].widget.attrs.update({"autocomplete": "off", "inputmode": "decimal"})


def _service() -> AssessmentService:
    return AssessmentService()


def _assessment(request: HttpRequest, assessment_id: UUID) -> Any:
    try:
        return _service().assessment(actor=request.user, assessment_id=assessment_id)
    except NotFound:
        raise Http404 from None


def _class_label(info: Any) -> str:
    if not info.header.bmi_class:
        return ""
    if info.bmi_zscore is not None:
        return growth.classify("bmi_for_age", info.bmi_zscore, age_months=info.age_months)[1]
    return next((str(label) for _low, code, label in ADULT_CLASSES if code == info.header.bmi_class), "")


def _rows(info: Any) -> list[dict[str, Any]]:
    values = dict(info.measures)
    return [
        {"label": label, "unit": unit, "value": values[code]}
        for code, (label, unit, _low, _high) in MEASURES.items()
        if code in values
    ]


def _growth_rows(info: Any) -> list[dict[str, Any]]:
    return [
        {
            "label": growth.INDICATORS[item.indicator][0],
            "item": item,
            "class_label": growth.classify(item.indicator, item.zscore, age_months=info.age_months)[1],
        }
        for item in info.growth
    ]


def _context(organization_id: UUID, info: Any, **values: Any) -> dict[str, Any]:
    return {
        "organization_id": organization_id,
        "info": info,
        "measure_rows": _rows(info),
        "growth_rows": _growth_rows(info),
        "bmi_class_label": _class_label(info),
        **values,
    }


@never_cache
@require_POST
@tenant_page()
def assessment_new(request: HttpRequest, organization_id: UUID, chart_id: UUID) -> HttpResponse:
    try:
        with transaction.atomic():
            info = _service().start(actor=request.user, chart_id=chart_id, idempotency_key=uuid4().hex)
    except (NotFound, Forbidden):
        raise Http404 from None
    return redirect("med_nutrition:assessment_edit", organization_id, info.header.sysid)


@never_cache
@require_POST
@tenant_page()
def appointment_assess(request: HttpRequest, organization_id: UUID, appointment_id: UUID) -> HttpResponse:
    """The "Avaliação nutricional" of an appointment: open the chart and the attendance through the records
    service (like its "Atender"), then a draft assessment linked to that encounter."""
    from applications.med_records.service_api import RecordsService
    from applications.med_scheduling.service_api import SchedulingService

    records = RecordsService()
    try:
        with transaction.atomic():
            detail = SchedulingService().appointment(actor=request.user, appointment_id=appointment_id)
            chart = records.open_chart(actor=request.user, patient_id=detail.appointment.patient_id)
            encounter = records.start_encounter(
                actor=request.user,
                chart_id=chart.sysid,
                appointment_id=appointment_id,
                idempotency_key=f"assess-{appointment_id}",
            )
            info = _service().start(
                actor=request.user,
                chart_id=chart.sysid,
                encounter_id=encounter.header.sysid,
                idempotency_key=f"appointment-{appointment_id}",
            )
    except (NotFound, Forbidden):
        raise Http404 from None
    except (InvalidInput, Conflict) as error:
        messages.error(request, str(error))
        return redirect("med_scheduling:appointment", organization_id, appointment_id)
    return redirect("med_nutrition:assessment_edit", organization_id, info.header.sysid)


@never_cache
@require_POST
@tenant_page()
def draft_assess(
    request: HttpRequest, organization_id: UUID, patient_id: UUID, chart_id: UUID, encounter_id: UUID
) -> HttpResponse:
    """The "Avaliação nutricional desta consulta" of the draft editor: a draft assessment linked to the encounter."""
    try:
        with transaction.atomic():
            info = _service().start(
                actor=request.user,
                chart_id=chart_id,
                encounter_id=encounter_id,
                idempotency_key=f"draft-{encounter_id}",
            )
    except (NotFound, Forbidden):
        raise Http404 from None
    if info.header.patient_id != patient_id:
        raise Http404
    return redirect("med_nutrition:assessment_edit", organization_id, info.header.sysid)


@never_cache
@tenant_page()
def assessment_edit(request: HttpRequest, organization_id: UUID, assessment_id: UUID) -> HttpResponse:
    info = _assessment(request, assessment_id)
    if not info.writable:
        return redirect("med_nutrition:assessment", organization_id, assessment_id)
    form = MeasuresForm(request.POST if request.method == "POST" else None, initial=dict(info.measures))
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            measures = tuple((code, value) for code, value in form.cleaned_data.items() if value is not None)
            protocols = tuple(request.POST.getlist("protocols"))
            try:
                with transaction.atomic():
                    info = _service().set_measures(
                        actor=request.user,
                        assessment_id=assessment_id,
                        measures=measures,
                        expected_revision=int(request.POST.get("revision", "0") or 0),
                    )
                    if protocols:
                        info = _service().compute(
                            actor=request.user,
                            assessment_id=assessment_id,
                            protocols=protocols,
                            expected_revision=info.header.revision,
                        )
            except InvalidInput as error:
                for key, problems in error.errors.items():
                    name = key.split(".", 1)[1] if key.startswith("measures.") else None
                    for problem in problems:
                        form.add_error(name if name in form.fields else None, problem)
            except Conflict:
                messages.error(request, gettext("A avaliação mudou enquanto você editava. Confira e salve de novo."))
                return redirect("med_nutrition:assessment_edit", organization_id, assessment_id)
            except (NotFound, Forbidden):
                raise Http404 from None
            else:
                messages.success(request, gettext("Avaliação calculada."))
                return redirect("med_nutrition:assessment_edit", organization_id, assessment_id)
    protocols = _service().protocols(actor=request.user, assessment_id=assessment_id)
    chosen = {item.protocol_code for item in info.compositions}
    return render(
        request,
        "med_nutrition/assessment_edit.html",
        _context(organization_id, info, form=form, protocols=protocols, chosen=chosen),
        status=status,
    )


REFUSAL_REASONS = {
    "required": _("vazio"),
    "not_a_number": _("não é número"),
    "out_of_range": _("fora da faixa"),
    "not_a_date": _("data inválida (use AAAA-MM-DD)"),
    "future": _("data futura"),
    "too_long": _("texto longo demais"),
    "columns": _("número de colunas diferente do cabeçalho"),
    "inconsistent": _("maior que o peso"),
}


class BioimpedanceForm(forms.Form):
    file = forms.FileField(label=_("Arquivo CSV"), help_text=_("Até 256 KB. O arquivo é lido e descartado."))

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["file"].widget.attrs["accept"] = ".csv,text/csv"


@never_cache
@tenant_page()
def assessment_bioimpedance(request: HttpRequest, organization_id: UUID, assessment_id: UUID) -> HttpResponse:
    """Import the canonical CSV of bioimpedance into the draft (RF-12): the report says which line was used
    and which lines were refused, by number and column only."""
    from .calc.bioimpedance import COLUMNS, MAX_BYTES

    info = _assessment(request, assessment_id)
    if not info.writable:
        return redirect("med_nutrition:assessment", organization_id, assessment_id)
    form = BioimpedanceForm(request.POST or None, request.FILES or None)
    report = None
    status = 200
    if request.method == "POST" and form.is_valid():
        upload = form.cleaned_data["file"]
        content = upload.read(MAX_BYTES + 1)
        try:
            with transaction.atomic():
                report = _service().import_bioimpedance(
                    actor=request.user,
                    assessment_id=assessment_id,
                    content=content,
                    expected_revision=int(request.POST.get("revision", "0") or 0),
                )
        except InvalidInput as error:
            status = 400
            for problems in error.errors.values():
                for problem in problems:
                    form.add_error("file", problem)
        except Conflict:
            messages.error(request, gettext("A avaliação mudou enquanto você importava. Confira e envie de novo."))
            return redirect("med_nutrition:assessment_bioimpedance", organization_id, assessment_id)
        except (NotFound, Forbidden):
            raise Http404 from None
        else:
            info = report.info
            if report.used_line is not None:
                messages.success(
                    request, gettext("Bioimpedância importada da linha %(line)s.") % {"line": report.used_line}
                )
    elif request.method == "POST":
        status = 400
    refusals = (
        [
            {"line": item.line, "column": item.column or "—", "reason": REFUSAL_REASONS.get(item.reason, item.reason)}
            for item in report.refused
        ]
        if report is not None
        else []
    )
    return render(
        request,
        "med_nutrition/assessment_bioimpedance.html",
        _context(organization_id, info, form=form, report=report, refusals=refusals, columns=COLUMNS),
        status=status,
    )


@never_cache
@tenant_page()
def assessment_finalize(request: HttpRequest, organization_id: UUID, assessment_id: UUID) -> HttpResponse:
    """The confirmation page of finalizing: what will be sealed, and the POST that seals it."""
    info = _assessment(request, assessment_id)
    if not info.writable:
        raise Http404
    if request.method == "POST":
        try:
            with transaction.atomic():
                result = _service().finalize(
                    actor=request.user,
                    assessment_id=assessment_id,
                    expected_revision=int(request.POST.get("revision", "0") or 0),
                )
        except Conflict as error:
            messages.error(request, str(error))
            return redirect("med_nutrition:assessment_edit", organization_id, assessment_id)
        except (NotFound, Forbidden):
            raise Http404 from None
        messages.success(request, gettext("Avaliação finalizada e selada."))
        if result.summary_saved:
            messages.info(request, gettext("O resumo foi gravado no atendimento do prontuário."))
        elif result.summary_reason:
            messages.warning(request, result.summary_reason)
        return redirect("med_nutrition:assessment", organization_id, assessment_id)
    return render(request, "med_nutrition/assessment_finalize.html", _context(organization_id, info))


@never_cache
@tenant_page()
def assessment_view(request: HttpRequest, organization_id: UUID, assessment_id: UUID) -> HttpResponse:
    info = _assessment(request, assessment_id)
    template = (
        "med_nutrition/assessment_print.html" if request.GET.get("print") == "1" else "med_nutrition/assessment.html"
    )
    return render(request, template, _context(organization_id, info))


@never_cache
@require_POST
@tenant_page()
def assessment_supersede(request: HttpRequest, organization_id: UUID, assessment_id: UUID) -> HttpResponse:
    try:
        with transaction.atomic():
            info = _service().supersede(actor=request.user, assessment_id=assessment_id, idempotency_key=uuid4().hex)
    except (NotFound, Forbidden):
        raise Http404 from None
    except Conflict as error:
        messages.error(request, str(error))
        return redirect("med_nutrition:assessment", organization_id, assessment_id)
    return redirect("med_nutrition:assessment_edit", organization_id, info.header.sysid)


@never_cache
@tenant_page()
def evolution_chart(request: HttpRequest, organization_id: UUID, chart_id: UUID) -> HttpResponse:
    """Weight, BMI and fat percentage over the finalized assessments of the chart: SVG drawn here, with the table."""
    from .charts import line_chart

    try:
        headers = [
            item for item in _service().assessments(actor=request.user, chart_id=chart_id) if item.status == "final"
        ]
    except NotFound:
        raise Http404 from None
    headers.sort(key=lambda item: item.assessed_at)
    if headers:
        from .trail import record

        record(
            request.user,
            chart_id=chart_id,
            table="assessment",
            target_id=headers[-1].sysid,
            via="page_med_nutrition_evolution",
        )
    series = {
        "weight": [(item.assessed_at, item.weight_kg) for item in headers if item.weight_kg is not None],
        "bmi": [(item.assessed_at, item.bmi) for item in headers if item.bmi is not None],
    }
    charts = [
        {"title": gettext("Peso (kg)"), "svg": line_chart(series["weight"], unit="kg"), "points": series["weight"]},
        {"title": gettext("IMC (kg/m²)"), "svg": line_chart(series["bmi"], unit="kg/m²"), "points": series["bmi"]},
    ]
    return render(
        request,
        "med_nutrition/evolution_chart.html",
        {"organization_id": organization_id, "charts": charts, "chart_id": chart_id, "headers": headers},
    )


@never_cache
@tenant_page()
def growth_chart(request: HttpRequest, organization_id: UUID, assessment_id: UUID, indicator: str) -> HttpResponse:
    """A WHO curve (z −3 to +3) with the points of the patient's finalized assessments up to this one."""
    from .charts import growth_curves

    if indicator not in ("weight_for_age", "height_for_age", "bmi_for_age", "head_circumference_for_age"):
        raise Http404
    info = _assessment(request, assessment_id)
    headers = _service().assessments(actor=request.user, chart_id=info.header.chart_id)
    points = []
    for header in headers:
        if header.status != "final" and header.sysid != info.header.sysid:
            continue
        detail = info if header.sysid == info.header.sysid else _assessment(request, header.sysid)
        found = next((item for item in detail.growth if item.indicator == indicator), None)
        if found is not None:
            points.append((Decimal(detail.age_days), found.value, found.zscore))
    if info.sex not in ("male", "female") or not points:
        raise Http404
    svg = growth_curves(indicator, sex=info.sex, points=sorted(points))
    return render(
        request,
        "med_nutrition/growth_chart.html",
        {
            "organization_id": organization_id,
            "info": info,
            "title": growth.INDICATORS[indicator][0],
            "svg": svg,
            "points": sorted(points),
        },
    )
