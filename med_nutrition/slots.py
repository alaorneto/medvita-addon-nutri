"""Contributions of the clinical nutrition app to the interface slots of the Medvita Core (plan, section 21.5).

By the slots' names only (``contribute``), never importing the owner's screens. Each ``context`` or
``visible`` authorizes again through this app's service (workspace **and** chart), so the
reception, a professional of another archive, another organization and a disabled app see nothing.
A contribution that shows clinical content records the read in the chart's trail
(``RecordsService.record_read``), with the slot as the origin.

| Slot | Contribution | Kind | Shows |
|---|---|---|---|
| ``med_patients.tabs`` | ``med_nutrition.nutrition_tab`` | tab | The "Nutrição" tab |
| ``med_records.clinical_highlights`` | ``med_nutrition.clinical`` | highlight | Dietary pattern and restrictions of the profile |
| ``med_records.chart_overview`` | ``med_nutrition.overview`` | panel, deferred | The nutrition profile of the chart |
| ``med_scheduling.appointment_actions`` | ``med_nutrition.assess`` | action | "Avaliação nutricional" (the patient's tab until the assessment exists) |
| ``med_records.encounter_draft_actions`` | ``med_nutrition.assess_draft`` | action | "Avaliação nutricional desta consulta" |
| ``med_patients.header_highlights`` | ``med_nutrition.status`` | highlight | Weight and BMI, pregnancy, plan in force |
| ``med_records.document_panels`` | ``med_nutrition.source`` | panel | The meal plan behind an issued document |
| ``med_patients.summary`` | ``med_nutrition.latest_panel`` | panel, deferred | The last five weights |
| ``med_scheduling.turn_highlights`` | ``med_nutrition.turn`` | highlight | Home, patient in turn: the last weight and the plan that ends |

The highlight and the panel read the patient's status from ``NutritionService.patient_status``, once per
request whatever the charts and the history (#69); the panels are deferred, out of the first response.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _

from .trail import record

APP = "med_nutrition"


def _service():
    from .service_api import NutritionService

    return NutritionService()


def _record_read(actor: Any, chart_id: UUID, profile_id: UUID, via: str) -> None:
    record(actor, chart_id=chart_id, table="nutritionprofile", target_id=profile_id, via=via)


def _reads_nutrition(*, actor: Any, patient_id: UUID) -> bool:
    """``visible`` of the tab: the workspace and some chart of the patient the actor reads (both kept for the
    request, shared with the status and the panels of the same page)."""
    from . import policies

    policies.require_workspace(actor)
    return bool(policies.patient_charts(actor=actor, patient_id=patient_id))


def _clinical_highlight(*, request: Any, actor: Any, patient_id: UUID, chart_id: UUID) -> Any:
    """Highlight of the clinical strip: the dietary pattern and restrictions; nothing before a profile."""
    from skeleton.system.slots import Highlight

    from .models import DietaryPattern, Restriction

    profile = _service().profile(actor=actor, chart_id=chart_id)
    if profile is None or profile.patient_id != patient_id:
        return None
    _record_read(actor, chart_id, profile.sysid, "slot_med_nutrition_clinical")
    pattern = DietaryPattern(profile.dietary_pattern).label
    restrictions = ", ".join(str(Restriction(code).label) for code in profile.restrictions)
    return Highlight(
        label=gettext("Nutrição"),
        value=str(pattern),
        tone="info",
        detail=restrictions,
        href_name="med_nutrition:patient_section",
        href_args=("patient_id",),
    )


def _overview(*, request: Any, actor: Any, patient_id: UUID, chart_id: UUID) -> dict[str, Any] | None:
    """Panel of the chart tab: the nutrition profile of the chart's patient, or the invitation to fill it."""
    from . import policies

    chart = policies.clinical_chart(actor=actor, chart_id=chart_id)
    if chart.patient_id != patient_id:
        return None
    policies.require_workspace(actor)
    profile = _service().profile(actor=actor, chart_id=chart_id)
    if profile is not None:
        _record_read(actor, chart_id, profile.sysid, "slot_med_nutrition_overview")
    return {"profile": profile, "patient_id": patient_id, "chart_id": chart_id}


def _assess_fits(*, actor: Any, appointment_id: UUID) -> bool:
    """``visible`` of the appointment action: arrived or in care, of a patient whose chart the actor writes."""
    from applications.med_records.service_api import RecordsService
    from applications.med_scheduling.service_api import SchedulingService

    detail = SchedulingService().appointment(actor=actor, appointment_id=appointment_id)
    if detail.appointment.status not in ("arrived", "in_progress"):
        return False
    if not _service().workspace(actor=actor).writable:
        return False
    charts = RecordsService().charts_for_patient(actor=actor, patient_id=detail.appointment.patient_id)
    archives = {item.sysid for item in RecordsService().archives(actor=actor) if item.writable}
    return any(chart.writable for chart in charts) or bool(archives)


def _assess_draft(*, request: Any, actor: Any, patient_id: UUID, chart_id: UUID, encounter_id: UUID) -> None:
    """Action of the draft editor: shown to who writes the workspace and the chart (else it hides)."""
    from applications.med_records.service_api import RecordsService
    from skeleton.service_api import Forbidden

    chart = RecordsService().chart(actor=actor, chart_id=chart_id)
    if chart.patient_id != patient_id or not chart.writable or not _service().workspace(actor=actor).writable:
        raise Forbidden()


def _record_assessment_read(actor: Any, header: Any, via: str) -> None:
    record(actor, chart_id=header.chart_id, table="assessment", target_id=header.sysid, via=via)


def _status(*, request: Any, actor: Any, patient_id: UUID) -> Any:
    """Highlight of the patient header: last weight and BMI with its class, "Gestante · N semanas" and the plan in
    force (at most three); nothing before a finalized assessment, an active pregnancy or a finalized plan.
    The whole status comes from one call of the service, whatever the charts and the history of the patient."""
    from skeleton.system.slots import Highlight

    from .calc.anthropometry import ADULT_CLASSES

    status = _service().patient_status(actor=actor, patient_id=patient_id)
    latest = status.assessments[0] if status.assessments else None
    items = []
    if latest is not None:
        _record_assessment_read(actor, latest, "slot_med_nutrition_status")
        labels = {code: str(label) for _low, code, label in ADULT_CLASSES}
        if latest.weight_kg is not None:
            items.append(Highlight(label=gettext("Peso"), value=str(latest.weight_kg), unit="kg", tone="info"))
        if latest.bmi is not None:
            items.append(
                Highlight(
                    label=gettext("IMC"),
                    value=str(latest.bmi),
                    unit="kg/m²",
                    tone="info",
                    detail=labels.get(latest.bmi_class, ""),
                    href_name="med_nutrition:patient_section",
                    href_args=("patient_id",),
                )
            )
    pregnancy = status.pregnancy
    if pregnancy is not None and pregnancy.gestational_days is not None:
        record(
            actor,
            chart_id=pregnancy.chart_id,
            table="pregnancyfollowup",
            target_id=pregnancy.sysid,
            via="slot_med_nutrition_status",
        )
        items.append(
            Highlight(
                label=gettext("Gestante"),
                value=str(pregnancy.gestational_days // 7),
                unit=gettext("semanas"),
                tone="info",
            )
        )
    current = status.plan
    if current is not None:
        record(
            actor, chart_id=current.chart_id, table="mealplan", target_id=current.sysid, via="slot_med_nutrition_status"
        )
        items.append(
            Highlight(
                label=gettext("Plano alimentar"),
                value=current.code,
                tone="info",
                href_name="med_nutrition:patient_section",
                href_args=("patient_id",),
            )
        )
    return tuple(items[:3]) or None


def _latest(*, request: Any, actor: Any, patient_id: UUID) -> dict[str, Any] | None:
    """Panel of the "Resumo" tab: the last five weights; nothing before a finalized assessment.

    Deferred: it runs in the request of its region, after the page (an unreadable patient reads as one
    without charts, and the panel hides). In the same request as the header highlight it reuses the status
    the highlight read (``NutritionService.patient_status`` is kept for the request)."""
    rows = _service().patient_status(actor=actor, patient_id=patient_id).assessments
    if not rows:
        return None
    _record_assessment_read(actor, rows[0], "slot_med_nutrition_latest")
    return {"rows": rows, "patient_id": patient_id}


PLAN_ENDS_SOON = 14  # Days before the end in which the plan is worth a word before the consultation.


def _turn(*, request: Any, actor: Any, appointment_id: UUID, patient_id: UUID) -> Any:
    """The patient in turn on the home of who attends: the last weight, and the plan that ended or is about to."""
    from django.utils.formats import date_format

    from skeleton.system.slots import Highlight

    from . import common, comparison

    status = _service().patient_status(actor=actor, patient_id=patient_id)
    found = []
    latest = next((item for item in status.assessments if item.weight_kg is not None), None)
    if latest is not None:
        _record_assessment_read(actor, latest, "slot_med_nutrition_turn")
        found.append(Highlight(label=gettext("Peso anterior"), value=comparison.quantity(latest.weight_kg, "kg")))
    plan = status.plan
    if plan is not None and plan.ends_on is not None:
        left = (plan.ends_on - common.today(actor)).days
        if left <= PLAN_ENDS_SOON:
            record(actor, chart_id=plan.chart_id, table="mealplan", target_id=plan.sysid, via="slot_med_nutrition_turn")
            found.append(
                Highlight(
                    label=gettext("Plano venceu em") if left < 0 else gettext("Plano vence em"),
                    value=date_format(plan.ends_on, "SHORT_DATE_FORMAT"),
                    tone="warning",
                )
            )
    return tuple(found) or None


def _document_plan(*, request: Any, actor: Any, document_id: UUID) -> dict[str, Any] | None:
    """Panel of an issued document of the chart: the plan it came from, for who reads that plan."""
    from .service_api import plan_of_document

    plan = plan_of_document(actor=actor, document_id=document_id)
    if plan is None:
        return None
    record(actor, chart_id=plan.chart_id, table="mealplan", target_id=plan.sysid, via="slot_med_nutrition_source")
    return {"plan": plan}


def contributions() -> tuple[Any, ...]:
    from skeleton.system.slots import SlotContribution

    def made(slot: str, name: str, label: Any, order: int = 32, **values: Any) -> SlotContribution:
        return SlotContribution(slot=slot, name=name, owner_app=APP, label=label, order=order, **values)

    return (
        made(
            "med_patients.tabs",
            "med_nutrition.nutrition_tab",
            _("Nutrição"),
            visible=_reads_nutrition,
            url_name="med_nutrition:patient_section",
        ),
        made("med_records.clinical_highlights", "med_nutrition.clinical", _("Nutrição"), context=_clinical_highlight),
        made(
            "med_records.chart_overview",
            "med_nutrition.overview",
            _("Nutrição clínica"),
            context=_overview,
            template="med_nutrition/_overview_panel.html",
            # Out of the chart tab's first response (#69), like the summary panel.
            deferred=True,
        ),
        made(
            "med_scheduling.appointment_actions",
            "med_nutrition.assess",
            _("Avaliação nutricional"),
            order=30,
            visible=_assess_fits,
            url_name="med_nutrition:appointment_assess",
            method="post",
        ),
        made(
            "med_records.encounter_draft_actions",
            "med_nutrition.assess_draft",
            _("Avaliação nutricional desta consulta"),
            context=_assess_draft,
            url_name="med_nutrition:draft_assess",
            method="post",
        ),
        made("med_patients.header_highlights", "med_nutrition.status", _("Nutrição"), context=_status),
        # Declared by the Medvita Core that brings the home by profile (medvita-core#460); inert before it.
        made(
            "med_scheduling.turn_highlights",
            "med_nutrition.turn",
            _("Peso e plano alimentar"),
            order=30,
            visible=lambda *, actor, appointment_id, patient_id: _reads_nutrition(actor=actor, patient_id=patient_id),
            context=_turn,
        ),
        made(
            "med_records.document_panels",
            "med_nutrition.source",
            _("Plano alimentar"),
            context=_document_plan,
            template="med_nutrition/_document_plan_panel.html",
        ),
        made(
            "med_patients.summary",
            "med_nutrition.latest_panel",
            _("Nutrição"),
            order=25,
            context=_latest,
            template="med_nutrition/_latest_panel.html",
            # Out of the first response (#69): the page draws a placeholder and the panel comes in its own
            # request, like the suite's panels of the summary (medvita-core#311).
            deferred=True,
        ),
    )


def contribute_all() -> None:
    """Called in ``ready()``: every contribution of the table, by the slots' names only."""
    from skeleton.system.slots import contribute

    for contribution in contributions():
        contribute(contribution)
