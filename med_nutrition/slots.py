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
| ``med_scheduling.appointment_actions`` | ``med_nutrition.evolution`` | action | "Ver evolução", when there is one |
| ``med_patients.home_to_finish`` | ``med_nutrition.home_to_finish`` | panel | Home: the own drafts and the plans about to end |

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
    """The patient in turn on the home of who attends: the last weight, and the plan about to end."""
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
                    label=gettext("Plano vence em"),
                    value=date_format(plan.ends_on, "SHORT_DATE_FORMAT"),
                    tone="warning",
                )
            )
    return tuple(found) or None


def _evolution_fits(*, actor: Any, appointment_id: UUID) -> bool:
    """``visible`` of "Ver evolução": arrived or in care, of a patient with a finalized assessment the actor reads."""
    from applications.med_scheduling.service_api import SchedulingService

    from . import policies
    from .models import Assessment

    policies.require_workspace(actor)
    row = SchedulingService().appointment(actor=actor, appointment_id=appointment_id).appointment
    if row.status not in ("arrived", "in_progress"):
        return False
    charts = policies.patient_charts(actor=actor, patient_id=row.patient_id)
    if not charts:
        return False
    return policies.charts_queryset(Assessment, actor=actor, charts=charts).filter(status="final").exists()


def _writes_nutrition(*, actor: Any, organization_id: UUID) -> bool:
    """``visible`` of the rows of the home: who writes nutrition here may have something to finish. The rows link
    to the pages of ``organization_id``, so it must be the organization of the context."""
    from skeleton.tenancy.context import current_context

    return organization_id == current_context().organization_id and _service().workspace(actor=actor).writable


def _to_finish(*, request: Any, actor: Any, organization_id: UUID) -> dict[str, Any] | None:
    """The own drafts and the plans about to end, each with the page that resolves it. The names come from the
    patients' service: a patient the actor does not read there gets no row."""
    from django.urls import reverse
    from django.utils.formats import date_format

    from applications.med_patients.service_api import PatientService, clinic_local

    work = _service().pending_work(actor=actor)
    ids = tuple(dict.fromkeys(item.patient_id for item in (*work.drafts, *work.ending_plans)))
    names = {item.sysid: item.display_name for item in PatientService().summaries(actor=actor, patient_ids=ids)}

    def day(value: Any) -> str:
        return date_format(value, "SHORT_DATE_FORMAT")

    pages = {
        "plan": (gettext("Plano de %(name)s"), "med_nutrition:plan_edit"),
        "assessment": (gettext("Avaliação de %(name)s"), "med_nutrition:assessment_edit"),
    }
    rows = []
    for item in work.drafts:
        if item.patient_id not in names:
            continue
        text, page = pages[item.kind]
        title = text % {"name": names[item.patient_id]}
        since = day(clinic_local(item.created_at, actor=actor).date())
        url = reverse(page, args=(organization_id, item.sysid))
        rows.append(
            {
                "title": title,
                "detail": gettext("Rascunho de %(day)s") % {"day": since},
                "icon": "files",
                "action": {"label": gettext("Continuar"), "url": url, "subject": title},
            }
        )
    for plan in work.ending_plans:
        if plan.patient_id not in names:
            continue
        title = gettext("Plano de %(name)s") % {"name": names[plan.patient_id]}
        url = reverse("med_nutrition:patient_section", args=(organization_id, plan.patient_id))
        rows.append(
            {
                "title": title,
                "detail": gettext("Vence em %(day)s") % {"day": day(plan.ends_on)},
                "icon": "calendar",
                "tone": "warning",
                "action": {"label": gettext("Ver"), "url": url, "subject": title},
            }
        )
    return {"rows": rows} if rows else None


def _document_plan(*, request: Any, actor: Any, document_id: UUID) -> dict[str, Any] | None:
    """Panel of an issued document of the chart: the plan it came from, for who reads that plan."""
    from .service_api import plan_of_document

    plan = plan_of_document(actor=actor, document_id=document_id)
    if plan is None:
        return None
    record(actor, chart_id=plan.chart_id, table="mealplan", target_id=plan.sysid, via="slot_med_nutrition_source")
    return {"plan": plan}


def _portal_links(*, request: Any, actor: Any, organization_id: UUID) -> Any:
    """The cards of the patient portal for the plan and its shopping list, while there is a plan to read."""
    from skeleton.system.slots import Highlight
    from skeleton.tenancy.context import current_context

    from .service_api import PlanService

    # The links carry the organization of the context: a subject of another one shows nothing.
    if organization_id != current_context().organization_id:
        return None
    plans = PlanService().portal_plans(actor=actor)
    if not plans:
        return None
    links = [
        Highlight(
            label=gettext("Meu plano alimentar"),
            value=gettext("Refeições e quantidades"),
            href_name="med_nutrition_portal:plan",
        )
    ]
    if any(plan.has_foods for plan in plans):
        links.append(
            Highlight(
                label=gettext("Lista de compras"),
                value=gettext("Para a semana"),
                href_name="med_nutrition_portal:shopping",
            )
        )
    return tuple(links)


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
        # Below 20: beside "Atender" on the patient in turn of the home (medvita-core, "Menu e início").
        made(
            "med_scheduling.appointment_actions",
            "med_nutrition.evolution",
            _("Ver evolução"),
            order=16,
            visible=_evolution_fits,
            url_name="med_nutrition:appointment_evolution",
        ),
        made(
            "med_patients.home_to_finish",
            "med_nutrition.home_to_finish",
            _("Planos e avaliações"),
            order=40,
            visible=_writes_nutrition,
            context=_to_finish,
            template="skeleton/web/components/action-list.html",
        ),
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
        # By name only: without the portal's app (medvita-business) the slot is not declared and this stays inert.
        made(
            "med_portal.home_links",
            "med_nutrition.portal_plan",
            _("Meu plano alimentar"),
            order=50,
            icon="documents",
            context=_portal_links,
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


def declare_slots() -> None:
    """The places other apps fill on this app's screens; called in ``ready()``.

    ``med_nutrition.plan_delivery`` is on "Entregar o plano ao paciente": who knows whether the patient has
    access to the portal is the portal's app, which says it there with a notice (#105)."""
    from skeleton.system.slots import Slot, declare_slot

    declare_slot(
        Slot(
            name="med_nutrition.plan_delivery",
            owner_app=APP,
            kind="notice",
            subject=("patient_id",),
            label=_("Entrega do plano alimentar"),
            limit=1,
            description=_("Se o paciente recebe pelo portal: quem tem acesso, convite pendente ou nenhum acesso."),
        )
    )


def contribute_all() -> None:
    """Called in ``ready()``: every contribution of the table, by the slots' names only."""
    from skeleton.system.slots import contribute

    for contribution in contributions():
        contribute(contribution)
