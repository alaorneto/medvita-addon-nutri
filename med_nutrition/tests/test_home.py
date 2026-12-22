"""What the nutrition app puts on the home of who attends (#104, "Menu e início" of the Medvita Core): the person's
own drafts and plans about to end, and "Ver evolução" beside "Atender" on the patient in turn."""

from __future__ import annotations

import re
from datetime import timedelta
from uuid import uuid4

import pytest
from django.urls import reverse

from skeleton.service_api import NotFound

from ..service_api import NutritionService, PlanService
from .helpers import arrived_appointment, clinic_day, next_monday_at
from .test_comparison import assess, chart_of, client_for  # noqa: F401 - chart_of is a fixture

MEASURES = (("weight_kg", 73), ("height_cm", 175))


def plan(actor, chart, *, ends_in=None):
    """A free plan of the chart: a draft, or finalized and valid until ``ends_in`` days from today."""
    service = PlanService()
    ends_on = clinic_day() + timedelta(days=ends_in) if ends_in is not None else None
    starts_on = clinic_day() - timedelta(days=30) if ends_in is not None else None
    info = service.draft(
        actor=actor,
        chart_id=chart.sysid,
        kind="free",
        starts_on=starts_on,
        ends_on=ends_on,
        idempotency_key=uuid4().hex,
    )
    if ends_in is None:
        return info
    info = service.add_meal(
        actor=actor,
        plan_id=info.header.sysid,
        label="Almoço",
        free_text="Arroz e feijão.",
        expected_revision=info.header.revision,
    )
    return service.finalize(actor=actor, plan_id=info.header.sysid, expected_revision=info.header.revision)


def box(user, clinic, name="med_patients.home_to_finish_box"):
    return client_for(user).get(
        reverse("web:dashboard-widget", kwargs={"organization_id": clinic.org_a.pk, "name": name}),
        headers={"X-Skeleton-Fragment": "1"},
    )


def test_the_pending_work_is_of_who_started_it(clinic, chart_of):  # noqa: F811
    _patient, chart = chart_of()
    _other, replaced = chart_of()
    _third, far = chart_of()
    with clinic.as_user(clinic.a.nutritionist) as actor:
        draft = plan(actor, chart)
        assessment = assess(actor, chart, 0, MEASURES, finalize=False)
        ending = plan(actor, chart, ends_in=7)
        plan(actor, replaced, ends_in=3)
        plan(actor, replaced, ends_in=60)  # the next plan exists: nothing to do about the first
        plan(actor, far, ends_in=8)
        found = NutritionService().pending_work(actor=actor)
        assert [(item.kind, item.sysid) for item in found.drafts] == [
            ("plan", draft.header.sysid),
            ("assessment", assessment.header.sysid),
        ]
        assert [item.sysid for item in found.ending_plans] == [ending.header.sysid]
    with clinic.as_user(clinic.a.doctor) as actor:  # reads the same charts, started nothing
        found = NutritionService().pending_work(actor=actor)
        assert (found.drafts, found.ending_plans) == ((), ())
    with clinic.as_user(clinic.b.nutritionist, clinic.org_b) as actor:
        found = NutritionService().pending_work(actor=actor)
        assert (found.drafts, found.ending_plans) == ((), ())
    with clinic.as_user(clinic.a.reception) as actor, pytest.raises(NotFound):
        NutritionService().pending_work(actor=actor)


def test_the_home_lists_what_to_finish_with_the_page_of_each(clinic, chart_of):  # noqa: F811
    patient, chart = chart_of()
    with clinic.as_user(clinic.a.nutritionist) as actor:
        draft = plan(actor, chart)
        assessment = assess(actor, chart, 0, MEASURES, finalize=False)
        plan(actor, chart, ends_in=2)
    page = box(clinic.a.nutritionist, clinic)
    html = page.content.decode()
    assert page.status_code == 200
    for name, row in (("plan_edit", draft), ("assessment_edit", assessment)):
        assert reverse(f"med_nutrition:{name}", args=(clinic.a.pk, row.header.sysid)) in html
    assert reverse("med_nutrition:patient_section", args=(clinic.a.pk, patient.sysid)) in html
    assert "Rascunho de" in html and "Vence em" in html
    doctor = box(clinic.a.doctor, clinic).content.decode()
    assert "Rascunho de" not in doctor and "Vence em" not in doctor


def test_the_evolution_of_the_patient_in_turn(clinic, chart_of, monkeypatch):  # noqa: F811
    from applications.med_scheduling.service_api import SchedulingService

    patient, chart = chart_of()
    appointment = arrived_appointment(clinic, clinic.a, patient.sysid)
    address = reverse("med_nutrition:appointment_evolution", args=(clinic.a.pk, appointment.sysid))

    def codes(user):
        with clinic.as_user(user) as actor:
            found = SchedulingService().appointment_actions(actor=actor, appointment_id=appointment.sysid)
        return [item.code for item in found]

    # A first visit has no evolution: neither the action nor the page.
    assert "med_nutrition.evolution" not in codes(clinic.a.nutritionist)
    assert client_for(clinic.a.nutritionist).get(address).status_code == 404
    with clinic.as_user(clinic.a.nutritionist) as actor:
        assess(actor, chart, 40, MEASURES)
        plan(actor, chart, ends_in=9)
    assert "med_nutrition.evolution" in codes(clinic.a.nutritionist)
    assert "med_nutrition.evolution" not in codes(clinic.a.reception)
    response = client_for(clinic.a.nutritionist).get(address)
    assert response["Location"] == reverse("med_nutrition:evolution_chart", args=(clinic.a.pk, chart.sysid))
    for user in (clinic.a.reception, clinic.b.nutritionist):
        assert client_for(user).get(address).status_code == 404

    monkeypatch.setattr("django.utils.timezone.now", lambda: next_monday_at(9) + timedelta(minutes=10))
    home = client_for(clinic.a.nutritionist).get(reverse("web:dashboard", kwargs={"organization_id": clinic.org_a.pk}))
    html = home.content.decode()
    if "dashboard/widgets/med_scheduling.now/" in html:
        html = box(clinic.a.nutritionist, clinic, "med_scheduling.now").content.decode()
    text = " ".join(re.sub(r"<[^>]+>", " ", html).split())
    assert address in html and "Ver evolução" in text
    assert "Peso anterior: 73 kg" in text
