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
| ``med_records.chart_overview`` | ``med_nutrition.overview`` | panel | The nutrition profile of the chart |
| ``med_scheduling.appointment_actions`` | ``med_nutrition.assess`` | action | "Avaliação nutricional" (the patient's tab until the assessment exists) |
| ``med_records.encounter_draft_actions`` | ``med_nutrition.assess_draft`` | action | "Avaliação nutricional desta consulta" |

The header highlights, the notices and the "Resumo" panel come with the assessment and the meal
plan (they need data this foundation does not have yet).
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _

from .trail import record

APP = "med_nutrition"
PROFILE_TABLE = "med_nutrition.nutritionprofile"


def _service():
    from .service_api import NutritionService

    return NutritionService()


def _record_read(actor: Any, chart_id: UUID, profile_id: UUID, via: str) -> None:
    from applications.med_records.service_api import RecordsService

    RecordsService().record_read(
        actor=actor, chart_id=chart_id, target_app=APP, target_table=PROFILE_TABLE, target_id=profile_id, via=via
    )


def _reads_nutrition(*, actor: Any, patient_id: UUID) -> bool:
    """``visible`` of the tab: the workspace and some chart of the patient the actor reads."""
    from applications.med_records.service_api import RecordsService

    _service().workspace(actor=actor)
    return bool(RecordsService().charts_for_patient(actor=actor, patient_id=patient_id))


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
    from applications.med_records.service_api import RecordsService

    chart = RecordsService().chart(actor=actor, chart_id=chart_id)
    if chart.patient_id != patient_id:
        return None
    _service().workspace(actor=actor)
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


def _latest_finalized(actor: Any, patient_id: UUID) -> tuple[Any, list[Any]]:
    """The patient's finalized assessments the actor reads (newest first), and the newest."""
    from applications.med_records.service_api import RecordsService

    from .service_api import AssessmentService

    _service().workspace(actor=actor)
    found = []
    for chart in RecordsService().charts_for_patient(actor=actor, patient_id=patient_id):
        found += [
            item
            for item in AssessmentService().assessments(actor=actor, chart_id=chart.sysid)
            if item.status == "final"
        ]
    found.sort(key=lambda item: item.assessed_at, reverse=True)
    return (found[0] if found else None), found


def _record_assessment_read(actor: Any, header: Any, via: str) -> None:
    from applications.med_records.service_api import RecordsService

    RecordsService().record_read(
        actor=actor,
        chart_id=header.chart_id,
        target_app=APP,
        target_table="med_nutrition.assessment",
        target_id=header.sysid,
        via=via,
    )


def _status(*, request: Any, actor: Any, patient_id: UUID) -> Any:
    """Highlight of the patient header: last weight and BMI with its class, "Gestante · N semanas" and the plan in
    force (at most three); nothing before a finalized assessment, an active pregnancy or a finalized plan."""
    from applications.med_records.service_api import RecordsService
    from skeleton.system.slots import Highlight

    from .calc.anthropometry import ADULT_CLASSES
    from .service_api import PregnancyService

    latest, _rows = _latest_finalized(actor, patient_id)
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
    for chart in RecordsService().charts_for_patient(actor=actor, patient_id=patient_id):
        pregnancy = PregnancyService().active(actor=actor, chart_id=chart.sysid)
        if pregnancy is not None and pregnancy.gestational_days is not None:
            record(
                actor,
                chart_id=chart.sysid,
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
            break
    current = _current_plan(actor, patient_id)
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


def _current_plan(actor: Any, patient_id: UUID) -> Any:
    """The plan in force: the newest finalized (not archived) plan whose validity has not ended."""
    from django.utils import timezone

    from applications.med_records.service_api import RecordsService
    from skeleton.service_api import NotFound

    from .service_api import PlanService

    today = timezone.localdate()
    for chart in RecordsService().charts_for_patient(actor=actor, patient_id=patient_id):
        try:
            plans = PlanService().plans(actor=actor, chart_id=chart.sysid)
        except NotFound:
            return None
        for plan in plans:
            if plan.status == "final" and (plan.ends_on is None or plan.ends_on >= today):
                return plan
    return None


def _latest(*, request: Any, actor: Any, patient_id: UUID) -> dict[str, Any] | None:
    """Panel of the "Resumo" tab: the last five weights; nothing before a finalized assessment."""
    latest, rows = _latest_finalized(actor, patient_id)
    if latest is None:
        return None
    _record_assessment_read(actor, latest, "slot_med_nutrition_latest")
    return {"rows": rows[:5], "patient_id": patient_id}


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
        ),
    )


def contribute_all() -> None:
    """Called in ``ready()``: every contribution of the table, by the slots' names only."""
    from skeleton.system.slots import contribute

    for contribution in contributions():
        contribute(contribution)
