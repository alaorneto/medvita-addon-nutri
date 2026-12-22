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
from django.urls import reverse
from django.utils.translation import gettext, ngettext
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from applications.med_patients.service_api import clinic_page
from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound

from . import comparison
from .calc import growth
from .calc.anthropometry import ADULT_MONTHS, MEASURES
from .clinical_page import author, chart_writable, frame, practice
from .service_api import AssessmentService

MAIN = ("weight_kg", "height_cm", "waist_cm", "hip_cm", "arm_cm", "calf_cm", "neck_cm", "diameter_wrist_cm")
SKINFOLDS = (
    "skinfold_chest_mm",
    "skinfold_abdominal_mm",
    "skinfold_thigh_mm",
    "skinfold_triceps_mm",
    "skinfold_subscapular_mm",
    "skinfold_suprailiac_mm",
    "skinfold_biceps_mm",
    "skinfold_midaxillary_mm",
)
RARE = ("diameter_humerus_cm", "diameter_femur_cm", "skinfold_calf_mm", "head_cm")
# Below this age the head circumference is a measure of every assessment (WHO curves up to 5 years).
HEAD_MONTHS = 60


class MeasuresForm(forms.Form):
    """The measures of a draft, each with its last value below it: ``previous`` is ``AssessmentService.previous``."""

    def __init__(self, *args, info=None, previous=None, **kwargs):
        super().__init__(*args, **kwargs)
        for code, (label, unit, low, high) in MEASURES.items():
            self.fields[code] = forms.DecimalField(
                label=f"{label} ({unit})",
                required=False,
                min_value=low,
                max_value=high,
                decimal_places=2,
                localize=True,
                help_text=self._before(code, unit, previous),
            )
            self.fields[code].widget.attrs.update({"autocomplete": "off", "inputmode": "decimal"})
        main, rare = MAIN, RARE
        if info is not None and info.age_months < HEAD_MONTHS:
            main, rare = (*MAIN[:2], "head_cm", *MAIN[2:]), RARE[:-1]
        filled = any(self.initial.get(code) is not None for code in rare)
        self.sections = (
            (_("Peso e medidas"), tuple((code, 3) for code in main)),
            (_("Dobras cutâneas"), tuple((code, 3) for code in SKINFOLDS)),
            (_("Outras medidas"), tuple((code, 3) for code in rare), {} if filled else {"collapsed": True}),
        )
        # An adult's height does not change between visits: the last one comes filled in, to confirm.
        height = self._last(previous, "height_cm")
        if (
            info is not None
            and info.age_months >= ADULT_MONTHS
            and height is not None
            and self.initial.get("height_cm") is None
        ):
            self.initial["height_cm"] = height.value
            self.fields["height_cm"].help_text = _("Da última avaliação")

    @staticmethod
    def _last(previous: Any, code: str) -> Any:
        return next((item for item in previous.measures if item.code == code), None) if previous is not None else None

    def _before(self, code: str, unit: str, previous: Any) -> str:
        if previous is None:
            return ""
        last = self._last(previous, code)
        if last is None:
            return gettext("Nunca medido")
        value = comparison.quantity(last.value, unit)
        if last.assessed_at == previous.header.assessed_at:
            return gettext("Anterior: %(value)s") % {"value": value}
        return gettext("Em %(date)s: %(value)s") % {"date": _day(last.assessed_at), "value": value}

    def measures(self) -> tuple[tuple[str, Decimal], ...]:
        """The valid values typed so far (all of them after ``is_valid``)."""
        return tuple(
            (code, value) for code, value in self.cleaned_data.items() if code in MEASURES and value is not None
        )


def _date(value: Any) -> str:
    from django.utils.formats import date_format

    return date_format(value, "SHORT_DATE_FORMAT")


def _day(moment: Any) -> str:
    """The day of an instant on the clock of the page (the clinic's)."""
    from django.utils import timezone

    return _date(timezone.localtime(moment))


def _service() -> AssessmentService:
    return AssessmentService()


def _assessment(request: HttpRequest, assessment_id: UUID) -> Any:
    try:
        return _service().assessment(actor=request.user, assessment_id=assessment_id)
    except NotFound:
        raise Http404 from None


def _previous(request: HttpRequest, info: Any) -> Any:
    return _service().previous(actor=request.user, assessment_id=info.header.sysid)


def _class_label(info: Any) -> str:
    return comparison.bmi_label(info.header.bmi_class, info.bmi_zscore, info.age_months)


def _measure_rows(info: Any, previous: Any) -> list[dict[str, Any]]:
    """Each measure with the value of the assessment before and the difference."""
    values = dict(info.measures)
    before = {item.code: item for item in previous.measures} if previous is not None else {}
    rows = []
    for code, (label, unit, _low, _high) in MEASURES.items():
        if code not in values:
            continue
        last = before.get(code)
        rows.append(
            {
                "label": label,
                "now": comparison.quantity(values[code], unit),
                "before": comparison.quantity(last.value, unit) if last is not None else "—",
                # A measure older than the assessment of the column says its own date.
                "before_at": last.assessed_at
                if last is not None and last.assessed_at != previous.header.assessed_at
                else None,
                "change": comparison.signed(
                    comparison.difference(values[code], last.value if last is not None else None), unit
                ),
            }
        )
    return rows


def _composition_rows(compositions: Any) -> list[dict[str, Any]]:
    from .calc import registry

    rows = []
    for item in compositions:
        label = gettext("Bioimpedância")
        if item.source != "bioimpedance":
            label = str(registry.get(item.protocol_code, item.protocol_version).label)
        rows.append(
            {
                "item": item,
                "label": label,
                "fat": comparison.quantity(item.fat_percent, "%"),
                "fat_mass": comparison.quantity(item.fat_mass_kg, "kg"),
                "lean_mass": comparison.quantity(item.lean_mass_kg, "kg"),
            }
        )
    return rows


def _energy_context(info: Any) -> dict[str, Any] | None:
    """The expenditure in words: the total, the target and where the total comes from."""
    from .calc import registry

    energy = info.energy
    if energy is None:
        return None
    parts = [
        {
            "label": gettext("Taxa basal × %(factor)s") % {"factor": comparison.number(energy.activity_factor)},
            # The other parts are stored rounded, and so is the total: this one is what is left of it.
            "kcal": energy.tee_kcal - energy.activities_kcal - energy.adjustments_kcal,
        }
    ]
    parts.extend(
        {
            "label": ngettext(
                "%(name)s, %(minutes)s min, %(days)s vez por semana",
                "%(name)s, %(minutes)s min, %(days)s vezes por semana",
                days,
            )
            % {"name": label, "minutes": minutes, "days": days},
            "kcal": None,
        }
        for _code, label, _met, minutes, days in energy.activities
    )
    if energy.activities:
        parts.append({"label": gettext("Exercício, média por dia"), "kcal": energy.activities_kcal})
    parts.extend({"label": label, "kcal": kcal} for _code, kcal, label in energy.clinical_adjustments)
    macros = dict(energy.target_macros)
    return {
        "info": energy,
        "formula": str(registry.get(energy.bmr_formula, energy.bmr_formula_version).label),
        "parts": parts,
        "macros": [
            {"label": label, "grams": macros[name]}
            for name, label in (
                ("protein_g", gettext("Proteína")),
                ("carbohydrate_g", gettext("Carboidrato")),
                ("lipid_g", gettext("Lipídio")),
            )
            if name in macros
        ],
    }


def _growth_rows(info: Any) -> list[dict[str, Any]]:
    return [
        {
            "label": growth.INDICATORS[item.indicator][0],
            "item": item,
            "class_label": growth.classify(item.indicator, item.zscore, age_months=info.age_months)[1],
        }
        for item in info.growth
    ]


def _context(
    request: HttpRequest,
    organization_id: UUID,
    info: Any,
    *,
    title: str = "",
    parents: tuple[tuple[str, str], ...] = (),
    **values: Any,
) -> dict[str, Any]:
    return {
        **frame(
            request,
            organization_id,
            patient_id=info.header.patient_id,
            chart_id=info.header.chart_id,
            title=title or gettext("Avaliação nutricional"),
            parents=parents,
        ),
        "info": info,
        "growth_rows": _growth_rows(info),
        "bmi_class_label": _class_label(info),
        "energy": _energy_context(info),
        **values,
    }


def _parent(organization_id: UUID, info: Any) -> tuple[tuple[str, str], ...]:
    """The way back of a page inside an assessment: the assessment itself."""
    route = "med_nutrition:assessment_edit" if info.writable else "med_nutrition:assessment"
    return (
        (
            gettext("Avaliação %(code)s") % {"code": info.header.code},
            reverse(route, args=(organization_id, info.header.sysid)),
        ),
    )


def _revision(request: HttpRequest) -> int:
    value = request.POST.get("revision", "")
    return int(value) if value.isdigit() else 0


def _so_far(info: Any, previous: Any, preview: Any) -> list[dict[str, str]]:
    """The "Até agora" of the editor: the BMI and the body composition of the values on the page, computed by the
    service with the code that saves them, plus the bioimpedance already imported."""
    rows = []
    if preview.bmi is not None:
        label = comparison.bmi_label(preview.bmi_class, preview.bmi_zscore, info.age_months)
        rows.append(
            {
                "label": gettext("IMC"),
                "value": comparison.quantity(preview.bmi, "kg/m²") + (f" · {label}" if label else ""),
            }
        )
    before = {item.protocol_code: item for item in previous.compositions} if previous is not None else {}
    found = [*preview.compositions, *(item for item in info.compositions if item.source == "bioimpedance")]
    for row in _composition_rows(found):
        item = row["item"]
        fat = row["fat"]
        last = before.get(item.protocol_code)
        if last is not None:
            fat += " · " + gettext("eram %(value)s") % {"value": comparison.quantity(last.fat_percent, "%")}
        rows.append({"label": gettext("Gordura"), "value": fat, "detail": row["label"], "protocol": item})
        if item.lean_mass_kg is not None:
            rows.append({"label": gettext("Massa magra"), "value": row["lean_mass"]})
    return rows


def _protocol_choices(info: Any, previous: Any, preview: Any, chosen: Any) -> list[dict[str, Any]]:
    """The protocols a person of this sex may use; the ones without every skinfold say how many are missing."""
    other = {"male": "_female", "female": "_male"}.get(info.sex)
    used = {item.protocol_code for item in previous.compositions} if previous is not None else set()
    rows = []
    for item in preview.protocols:
        if other is not None and item.code.endswith(other):
            continue
        note = ""
        if not item.available:
            note = item.reason
            if item.missing_skinfolds and info.sex in ("male", "female"):
                note = ngettext("falta %(count)s dobra", "faltam %(count)s dobras", item.missing_skinfolds) % {
                    "count": item.missing_skinfolds
                }
        elif item.code in used:
            note = gettext("usado em %(date)s") % {"date": _day(previous.header.assessed_at)}
        rows.append({"item": item, "checked": item.available and item.code in chosen, "note": note})
    return rows


@never_cache
@require_POST
@clinic_page()
def assessment_new(request: HttpRequest, organization_id: UUID, chart_id: UUID) -> HttpResponse:
    try:
        with transaction.atomic():
            info = _service().start(actor=request.user, chart_id=chart_id, idempotency_key=uuid4().hex)
    except (NotFound, Forbidden):
        raise Http404 from None
    return redirect("med_nutrition:assessment_edit", organization_id, info.header.sysid)


@never_cache
@require_POST
@clinic_page()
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
@require_GET
@clinic_page()
def appointment_evolution(request: HttpRequest, organization_id: UUID, appointment_id: UUID) -> HttpResponse:
    """The "Ver evolução" of an appointment: to the evolution of the chart with the newest finalized assessment."""
    from applications.med_scheduling.service_api import SchedulingService

    from .service_api import NutritionService

    try:
        detail = SchedulingService().appointment(actor=request.user, appointment_id=appointment_id)
        status = NutritionService().patient_status(actor=request.user, patient_id=detail.appointment.patient_id)
    except (NotFound, Forbidden):
        raise Http404 from None
    if not status.assessments:
        raise Http404
    return redirect("med_nutrition:evolution_chart", organization_id, status.assessments[0].chart_id)


@never_cache
@require_POST
@clinic_page()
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


def _linked_encounter(request: HttpRequest, info: Any) -> Any:
    """The attendance the assessment is linked to, when this person still reads it."""
    from applications.med_records.service_api import RecordsService

    if info.encounter_id is None:
        return None
    try:
        return RecordsService().encounter(actor=request.user, encounter_id=info.encounter_id).header
    except NotFound:
        return None


# What the buttons of the editor do after saving: ``next`` of the form -> the page to open.
AFTER_SAVING = {
    "finalize": "med_nutrition:assessment_finalize",
    "energy": "med_nutrition:assessment_energy",
    "bioimpedance": "med_nutrition:assessment_bioimpedance",
}


@never_cache
@clinic_page()
def assessment_edit(request: HttpRequest, organization_id: UUID, assessment_id: UUID) -> HttpResponse:
    """The draft: the measures with the previous one beside, the skinfold protocols and, as one types, what they
    give (the page posts itself with ``action=preview``: nothing is saved and the numbers come from the service)."""
    info = _assessment(request, assessment_id)
    if not info.writable:
        return redirect("med_nutrition:assessment", organization_id, assessment_id)
    previous = _previous(request, info)
    form = MeasuresForm(
        request.POST if request.method == "POST" else None,
        initial=dict(info.measures),
        info=info,
        previous=previous,
    )
    chosen = {item.protocol_code for item in info.compositions}
    typed = tuple((code, value) for code, value in form.initial.items() if value is not None)
    status = 200
    if request.method == "POST":
        valid = form.is_valid()
        typed = form.measures()
        protocols = tuple(request.POST.getlist("protocols"))[:10]
        chosen = set(protocols)
        if request.POST.get("action") == "preview":
            return _edit_response(request, organization_id, info, previous, form, typed, chosen, fragment=True)
        status = 400
        if (
            valid
            and request.POST.get("next") == "finalize"
            and not {"weight_kg", "height_cm"} & {code for code, _value in typed}
        ):
            form.add_error("weight_kg", gettext("Registre ao menos o peso ou a estatura antes de finalizar."))
        elif valid:
            try:
                with transaction.atomic():
                    saved = _service().set_measures(
                        actor=request.user,
                        assessment_id=assessment_id,
                        measures=typed,
                        expected_revision=_revision(request),
                    )
                    if protocols:
                        _service().compute(
                            actor=request.user,
                            assessment_id=assessment_id,
                            protocols=protocols,
                            expected_revision=saved.header.revision,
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
                after = AFTER_SAVING.get(request.POST.get("next", ""))
                if after is None:
                    messages.success(request, gettext("Rascunho salvo e calculado."))
                return redirect(after or "med_nutrition:assessment_edit", organization_id, assessment_id)
    return _edit_response(request, organization_id, info, previous, form, typed, chosen, status=status)


def _edit_response(
    request: HttpRequest,
    organization_id: UUID,
    info: Any,
    previous: Any,
    form: MeasuresForm,
    typed: tuple[tuple[str, Decimal], ...],
    chosen: Any,
    *,
    fragment: bool = False,
    status: int = 200,
) -> HttpResponse:
    try:
        preview = _service().preview(
            actor=request.user,
            assessment_id=info.header.sysid,
            measures=typed,
            protocols=tuple(sorted(chosen - {"bia"}))[:10],
        )
    except (NotFound, Forbidden, Conflict):
        raise Http404 from None
    parts = {
        "info": info,
        "so_far": _so_far(info, previous, preview),
        "protocols": _protocol_choices(info, previous, preview, chosen),
    }
    if fragment:
        return render(request, "med_nutrition/_assessment_live.html", parts)
    return render(
        request,
        "med_nutrition/assessment_edit.html",
        _context(
            request,
            organization_id,
            info,
            form=form,
            previous=previous,
            encounter=_linked_encounter(request, info),
            bioimpedance=next((item for item in info.compositions if item.source == "bioimpedance"), None),
            **{name: value for name, value in parts.items() if name != "info"},
        ),
        status=status,
    )


REFUSAL_REASONS = {
    "required": _("Está vazia"),
    "not_a_number": _("Não é um número"),
    "out_of_range": _("Está fora da faixa possível"),
    "not_a_date": _("Não é uma data como 2026-12-21"),
    "future": _("É uma data que ainda não chegou"),
    "too_long": _("O texto é longo demais"),
    "columns": _("A linha tem um número de colunas diferente da primeira linha"),
    "inconsistent": _("É maior que o peso"),
}


class BioimpedanceForm(forms.Form):
    file = forms.FileField(label=_("Arquivo CSV"), help_text=_("Até 256 KB. O arquivo é lido e descartado."))

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["file"].widget.attrs["accept"] = ".csv,text/csv"


@never_cache
@clinic_page()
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
                    expected_revision=_revision(request),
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
                if not report.refused:
                    return redirect("med_nutrition:assessment_edit", organization_id, assessment_id)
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
        _context(
            request,
            organization_id,
            info,
            title=gettext("Importar bioimpedância"),
            parents=_parent(organization_id, info),
            form=form,
            report=report,
            refusals=refusals,
            columns=COLUMNS,
        ),
        status=status,
    )


def _check_rows(info: Any, previous: Any) -> list[dict[str, str]]:
    """The values to check before sealing, each with its change since the assessment before."""
    header = info.header
    last = previous.header if previous is not None else None
    before = {item.code: item.value for item in previous.measures} if previous is not None else {}

    def with_change(value: Any, unit: str, delta: Decimal | None) -> str:
        text = comparison.quantity(value, unit)
        return text if delta is None else f"{text} · {comparison.change(delta, unit)}"

    rows = []
    values = dict(info.measures)
    for code in ("weight_kg", "waist_cm", "height_cm"):
        if code in values:
            label, unit = MEASURES[code][:2]
            delta = comparison.difference(values[code], before.get(code)) if code != "height_cm" else None
            rows.append({"label": str(label), "value": with_change(values[code], unit, delta)})
    if header.fat_percent is not None:
        rows.append(
            {
                "label": gettext("Gordura"),
                "value": with_change(header.fat_percent, "%", comparison.fat_difference(header, last)),
            }
        )
    if header.bmi is not None:
        label = _class_label(info)
        rows.append(
            {
                "label": gettext("IMC"),
                "value": comparison.quantity(header.bmi, "kg/m²") + (f" · {label}" if label else ""),
            }
        )
    if info.energy is not None:
        rows.append({"label": gettext("Gasto total"), "value": comparison.quantity(info.energy.tee_kcal, "kcal")})
        if info.energy.target_kcal:
            rows.append(
                {
                    "label": gettext("Meta"),
                    "value": gettext("%(kcal)s kcal por dia") % {"kcal": comparison.number(info.energy.target_kcal)},
                }
            )
    return rows


@never_cache
@clinic_page()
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
                    expected_revision=_revision(request),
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
    previous = _previous(request, info)
    encounter = _linked_encounter(request, info)
    return render(
        request,
        "med_nutrition/assessment_finalize.html",
        _context(
            request,
            organization_id,
            info,
            title=gettext("Finalizar avaliação"),
            parents=_parent(organization_id, info),
            check_rows=_check_rows(info, previous),
            # The summary goes only to the attendance this person is still writing.
            summary_goes=encounter is not None and not encounter.signed and encounter.author_id == request.user.pk,
        ),
    )


@never_cache
@clinic_page()
def assessment_view(request: HttpRequest, organization_id: UUID, assessment_id: UUID) -> HttpResponse:
    """The assessment beside the one before it; ``?print=1`` is its sheet."""
    info = _assessment(request, assessment_id)
    previous = _previous(request, info)
    printing = request.GET.get("print") == "1"
    return render(
        request,
        "med_nutrition/assessment_print.html" if printing else "med_nutrition/assessment.html",
        _context(
            request,
            organization_id,
            info,
            previous=previous,
            measure_rows=_measure_rows(info, previous),
            composition_rows=_composition_rows(info.compositions),
            author=author(request, info.header.author_id),
            can_write=chart_writable(request, info.header.chart_id)[0],
            practice=practice(request) if printing else None,
            check_rows=_check_rows(info, previous) if printing else (),
        ),
    )


@never_cache
@require_POST
@clinic_page()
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


def _evolution_sentence(first: Any, last: Any) -> str:
    """ "De 12/08/2026 a 21/12/2026: 5 kg a menos, cintura 6 cm menor e 3,4 pontos a menos de gordura."""
    parts = []
    weight = comparison.difference(last.weight_kg, first.weight_kg)
    if weight is not None:
        parts.append(gettext("mesmo peso") if weight == 0 else comparison.change(weight, "kg"))
    waist = comparison.difference(last.waist_cm, first.waist_cm)
    if waist is not None:
        size = {"size": comparison.quantity(abs(waist), "cm")}
        if waist == 0:
            parts.append(gettext("mesma cintura"))
        elif waist < 0:
            parts.append(gettext("cintura %(size)s menor") % size)
        else:
            parts.append(gettext("cintura %(size)s maior") % size)
    fat = comparison.fat_difference(last, first)
    if fat is not None:
        points = {"points": comparison.number(abs(fat))}
        if fat == 0:
            parts.append(gettext("mesma gordura"))
        elif fat < 0:
            parts.append(gettext("%(points)s pontos a menos de gordura") % points)
        else:
            parts.append(gettext("%(points)s pontos a mais de gordura") % points)
    if not parts:
        return ""
    text = (
        parts[0]
        if len(parts) == 1
        else gettext("%(first)s e %(last)s")
        % {
            "first": ", ".join(parts[:-1]),
            "last": parts[-1],
        }
    )
    return gettext("De %(start)s a %(end)s: %(changes)s.") % {
        "start": _day(first.assessed_at),
        "end": _day(last.assessed_at),
        "changes": text,
    }


@never_cache
@clinic_page()
def evolution_chart(request: HttpRequest, organization_id: UUID, chart_id: UUID) -> HttpResponse:
    """The finalized assessments of the chart in one table, with what changed since the one before, and the
    curves of weight, waist and body fat (SVG drawn here)."""
    from .charts import line_chart

    try:
        headers = comparison.standing(_service().assessments(actor=request.user, chart_id=chart_id))
        writable, patient_id = chart_writable(request, chart_id)
    except NotFound:
        raise Http404 from None
    if headers:
        from .trail import record

        record(
            request.user,
            chart_id=chart_id,
            table="assessment",
            target_id=headers[-1].sysid,
            via="page_med_nutrition_evolution",
        )
    rows = []
    for index, item in enumerate(headers):
        before = headers[index - 1] if index else None
        rows.append(
            {
                "item": item,
                "weight": comparison.quantity(item.weight_kg, "kg"),
                "change": comparison.signed(comparison.difference(item.weight_kg, before.weight_kg), "kg")
                if before is not None
                else gettext("Primeira"),
                "bmi": comparison.number(item.bmi),
                "waist": comparison.quantity(item.waist_cm, "cm"),
                "fat": comparison.quantity(item.fat_percent, "%"),
            }
        )
    # A curve of the body fat follows one protocol only: the one of the last assessment that has it.
    protocol = next((item.fat_protocol for item in reversed(headers) if item.fat_percent is not None), "")
    charts = []
    for title, unit, points in (
        (gettext("Peso"), "kg", [(item.assessed_at, item.weight_kg) for item in headers if item.weight_kg is not None]),
        (
            gettext("Cintura"),
            "cm",
            [(item.assessed_at, item.waist_cm) for item in headers if item.waist_cm is not None],
        ),
        (
            gettext("Gordura corporal"),
            "%",
            [
                (item.assessed_at, item.fat_percent)
                for item in headers
                if item.fat_percent is not None and item.fat_protocol == protocol
            ],
        ),
    ):
        if len(points) > 1:
            charts.append({"title": title, "svg": line_chart(points, unit=unit)})
    return render(
        request,
        "med_nutrition/evolution_chart.html",
        {
            **frame(request, organization_id, patient_id=patient_id, chart_id=chart_id, title=gettext("Evolução")),
            "chart_id": chart_id,
            "rows": list(reversed(rows)),
            "charts": charts,
            "sentence": _evolution_sentence(headers[0], headers[-1]) if len(headers) > 1 else "",
            "several_protocols": len({item.fat_protocol for item in headers if item.fat_protocol}) > 1,
            "writable": writable,
        },
    )


@never_cache
@clinic_page()
def growth_chart(request: HttpRequest, organization_id: UUID, assessment_id: UUID, indicator: str) -> HttpResponse:
    """A WHO curve (z −3 to +3) with the points of the finalized assessments of the chart, this one included."""
    from .charts import growth_curves

    if indicator not in ("weight_for_age", "height_for_age", "bmi_for_age", "head_circumference_for_age"):
        raise Http404
    info = _assessment(request, assessment_id)
    points = _service().growth(actor=request.user, assessment_id=assessment_id, indicator=indicator)
    if info.sex not in ("male", "female") or not points:
        raise Http404
    rows = [
        {
            "point": item,
            "age": comparison.age(item.age_days, item.age_months),
            "value": comparison.quantity(item.value, growth_unit(indicator)),
            "zscore": comparison.number(item.zscore),
            "percentile": comparison.number(item.percentile),
            "class_label": growth.classify(indicator, item.zscore, age_months=item.age_months)[1],
        }
        for item in points
    ]
    return render(
        request,
        "med_nutrition/growth_chart.html",
        _context(
            request,
            organization_id,
            info,
            title=str(growth.INDICATORS[indicator][0]),
            parents=_parent(organization_id, info),
            heading=growth.INDICATORS[indicator][0],
            svg=growth_curves(
                indicator, sex=info.sex, points=[(Decimal(item.age_days), item.value, item.zscore) for item in points]
            ),
            rows=list(reversed(rows)),
            last=rows[-1],
        ),
    )


def growth_unit(indicator: str) -> str:
    return "kg/m²" if indicator == "bmi_for_age" else str(MEASURES[growth.INDICATORS[indicator][1]][1])
