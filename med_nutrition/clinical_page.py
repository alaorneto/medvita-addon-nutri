"""The frame of every page about one patient (#104): who it is, the allergies, the patient's tabs and the way back.

Shared by the assessment, survey, pregnancy and photo pages (and meant for the plan pages): a view calls
``frame`` with what it already authorized and includes ``med_nutrition/_patient_bar.html``. The name goes
in the page, never in its ``<title>``, in an address or in a message.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from django.http import HttpRequest
from django.urls import NoReverseMatch, reverse
from django.utils.translation import gettext

from skeleton.service_api import NotFound

# The core's state codes that lend their tone to a chip with its own text (``status_badge:text``).
CHIP = {"warning": "pending", "danger": "failed", "brand": "running", "success": "active", "neutral": "draft"}


def chip(tone: str, text: str) -> dict[str, str]:
    """A chip of ``now-panel.html`` and of the patient bar: a text in one of the five fixed tones."""
    return {"code": CHIP[tone], "text": text}


def patient_tabs(request: HttpRequest, organization_id: UUID, patient_id: UUID) -> list[dict[str, Any]]:
    """The tabs of the patient page, with "Nutrição" as the current one."""
    from applications.med_patients.service_api import PatientService

    tabs = []
    for tab in PatientService().page_tabs(actor=request.user, patient_id=patient_id):
        try:
            address = reverse(tab.url_name, args=(organization_id, patient_id))
        except NoReverseMatch:
            continue
        tabs.append(
            {"label": tab.label, "icon": tab.icon, "url": address, "current": tab.code == "med_nutrition.nutrition"}
        )
    return tabs


def allergy_chips(request: HttpRequest, chart_id: UUID) -> list[dict[str, str]]:
    """The active allergies of the chart, severe first; the records service writes the read in the trail."""
    from applications.med_records.service_api import RecordsService

    chips = []
    for item in RecordsService().allergies(actor=request.user, chart_id=chart_id):
        if item.status != "active":
            continue
        if item.severity == "severe":
            chips.append(chip("danger", gettext("Alergia grave: %(name)s") % {"name": item.substance}))
        else:
            chips.append(chip("warning", gettext("Alergia: %(name)s") % {"name": item.substance}))
    return chips


def frame(
    request: HttpRequest,
    organization_id: UUID,
    *,
    patient_id: UUID,
    chart_id: UUID,
    title: str,
    parents: tuple[tuple[str, str], ...] = (),
) -> dict[str, Any]:
    """The context of ``_patient_bar.html`` and of the breadcrumb: patient, "Nutrição", ``parents`` and ``title``.

    ``parents`` are ``(label, url)``. Who reads the chart but not the patient's registry gets the page
    without the name and the tabs.
    """
    from applications.med_patients.service_api import PatientService

    try:
        patient = PatientService().header(actor=request.user, patient_id=patient_id)
        tabs = patient_tabs(request, organization_id, patient_id)
    except NotFound:
        patient, tabs = None, []
    crumbs = []
    if patient is not None:
        crumbs.append(
            {"label": patient.display_name, "url": reverse("med_patients:detail", args=(organization_id, patient_id))}
        )
    crumbs.append(
        {
            "label": gettext("Nutrição"),
            "url": reverse("med_nutrition:patient_section", args=(organization_id, patient_id)),
        }
    )
    crumbs.extend({"label": label, "url": url} for label, url in parents)
    crumbs.append({"label": title})
    return {
        "organization_id": organization_id,
        "patient_header": patient,
        "patient_allergies": allergy_chips(request, chart_id),
        "tabs": tabs,
        "breadcrumbs": crumbs,
    }


def chart_writable(request: HttpRequest, chart_id: UUID) -> tuple[bool, UUID]:
    """Whether the person records nutrition in the chart (the workspace **and** the chart), and its patient.

    ``NotFound`` when either side denies the read. Only decides which buttons show: the services check again."""
    from . import policies
    from .service_api import NutritionService

    workspace = NutritionService().workspace(actor=request.user)
    chart = policies.clinical_chart(actor=request.user, chart_id=chart_id)
    return bool(chart.writable and workspace.writable), chart.patient_id


def practice(request: HttpRequest) -> Any:
    """The clinic's name and address for the head of a printed sheet, or ``None``."""
    from applications.med_scheduling.service_api import SchedulingService

    try:
        return SchedulingService().practice(actor=request.user)
    except NotFound:
        return None


def author(request: HttpRequest, user_id: UUID) -> str:
    """Who wrote a record, with the council when the professional has one; empty when the practice is unreadable."""
    from applications.med_scheduling.service_api import SchedulingService

    try:
        people = SchedulingService().professionals(actor=request.user, active_only=False)
    except NotFound:
        return ""
    found = next((item for item in people if item.user_id == user_id), None)
    if found is None:
        return ""
    return f"{found.display_name} · {found.council_label}" if found.council_label else found.display_name
