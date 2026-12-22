"""The contributions of the clinical nutrition app to the slots of the Medvita Core, under the core's contract."""

from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest

from skeleton.testing.slots import DEFERRED_PANEL_STEPS, SLOT_CONTRACT_STEPS, assert_slot_contract

from .helpers import admin_trail, arrived_appointment, patient_with_chart, save_profile, setup_workspace


@pytest.fixture
def both(clinic):
    """A and B with the workspace shared with the professionals, and one person of both in the professionals."""
    for side in (clinic.a, clinic.b):
        setup_workspace(clinic, side)
    person = clinic.shared_person("nutri-slots", ("professionals",))
    scenario = SimpleNamespace(a=clinic.org_a, b=clinic.org_b, admin_a=clinic.a.admin)
    return SimpleNamespace(clinic=clinic, person=person, scenario=scenario)


def _chart(both, organization, *, profile=True):
    side = both.clinic.side(organization)
    patient, chart = patient_with_chart(both.clinic, side)
    if profile:
        save_profile(both.clinic, side, side.nutritionist, chart.sysid)
    return patient, chart


def patient_subject(both, organization):
    patient, _chart_row = _chart(both, organization, profile=False)
    return {"patient_id": patient.sysid}


def chart_subject(both, organization):
    patient, chart = _chart(both, organization)
    return {"patient_id": patient.sysid, "chart_id": chart.sysid}


def draft_subject(both, organization):
    from applications.med_records.service_api import RecordsService

    side = both.clinic.side(organization)
    patient, chart = _chart(both, organization)
    with both.clinic.as_user(both.person, organization) as actor:
        encounter = RecordsService().start_encounter(actor=actor, chart_id=chart.sysid, idempotency_key=uuid4().hex)
    del side
    return {"patient_id": patient.sysid, "chart_id": chart.sysid, "encounter_id": encounter.header.sysid}


def finalized_subject(both, organization):
    from datetime import date
    from decimal import Decimal

    from ..service_api import AssessmentService

    side = both.clinic.side(organization)
    patient, chart = patient_with_chart(both.clinic, side, birth_date=date(1990, 1, 1), sex="female")
    with both.clinic.as_user(side.nutritionist, organization) as actor:
        draft = AssessmentService().start(actor=actor, chart_id=chart.sysid, idempotency_key=uuid4().hex)
        info = AssessmentService().set_measures(
            actor=actor,
            assessment_id=draft.header.sysid,
            measures=(("weight_kg", Decimal("60")), ("height_cm", Decimal("165"))),
            expected_revision=draft.header.revision,
        )
        AssessmentService().finalize(
            actor=actor, assessment_id=draft.header.sysid, expected_revision=info.header.revision
        )
    return {"patient_id": patient.sysid}


def appointment_subject(both, organization):
    side = both.clinic.side(organization)
    patient, _chart_row = _chart(both, organization, profile=False)
    return {"appointment_id": arrived_appointment(both.clinic, side, patient.sysid).sysid}


def turn_subject(both, organization):
    """A patient with a finalized assessment whose appointment arrived."""
    side = both.clinic.side(organization)
    patient_id = finalized_subject(both, organization)["patient_id"]
    return {"appointment_id": arrived_appointment(both.clinic, side, patient_id).sysid, "patient_id": patient_id}


def evolution_subject(both, organization):
    return {"appointment_id": turn_subject(both, organization)["appointment_id"]}


def home_subject(both, organization):
    """A draft of the person who opens the home."""
    from ..service_api import AssessmentService

    _patient, chart = _chart(both, organization, profile=False)
    with both.clinic.as_user(both.person, organization) as actor:
        AssessmentService().start(actor=actor, chart_id=chart.sysid, idempotency_key=uuid4().hex)
    return {"organization_id": organization.pk}


def document_subject(both, organization):
    """A finalized plan issued as a document of the chart by the side's nutritionist."""
    from decimal import Decimal

    from applications.med_foods.service_api import CustomFoodInput, FoodService

    from ..service_api import PlanItemInput, PlanService

    side = both.clinic.side(organization)
    _patient, chart = _chart(both, organization)
    with both.clinic.as_user(side.admin, organization) as admin:
        if not FoodService().is_set_up(actor=admin):
            FoodService().setup(
                actor=admin, member_group_ids=(side.groups["professionals"],), idempotency_key="library"
            )
    plans = PlanService()
    with both.clinic.as_user(side.nutritionist, organization) as actor:
        food = FoodService().create_custom_food(
            actor=actor, data=CustomFoodInput(name="Arroz", nutrients=(("energy_kcal", Decimal("128")),))
        )
        plan = plans.draft(actor=actor, chart_id=chart.sysid, idempotency_key=uuid4().hex)
        plan = plans.add_meal(
            actor=actor, plan_id=plan.header.sysid, label="Almoço", expected_revision=plan.header.revision
        )
        plan = plans.add_item(
            actor=actor,
            plan_id=plan.header.sysid,
            meal_id=plan.meals[0].sysid,
            data=PlanItemInput(food.ref, Decimal("100")),
            expected_revision=plan.header.revision,
        )
        plan = plans.finalize(actor=actor, plan_id=plan.header.sysid, expected_revision=plan.header.revision)
        plan = plans.issue_document(actor=actor, plan_id=plan.header.sysid)
    return {"document_id": plan.document_id}


CONTRACTS = {
    "med_nutrition.nutrition_tab": patient_subject,
    "med_nutrition.clinical": chart_subject,
    "med_nutrition.overview": chart_subject,
    "med_nutrition.assess": appointment_subject,
    "med_nutrition.draft_card": draft_subject,
    "med_nutrition.new_plan": chart_subject,
    "med_nutrition.status": finalized_subject,
    "med_nutrition.latest_panel": finalized_subject,
    "med_nutrition.source": document_subject,
    "med_nutrition.turn": turn_subject,
    "med_nutrition.evolution": evolution_subject,
    "med_nutrition.home_to_finish": home_subject,
}


DEFERRED = {"med_nutrition.latest_panel", "med_nutrition.overview"}


@pytest.mark.parametrize("name", sorted(CONTRACTS))
def test_each_contribution_passes_the_core_slot_contract(both, name):
    """Default deny (the reception), both apps switched off, organization B, a failing context and the links."""
    steps = assert_slot_contract(
        name,
        scenario=both.scenario,
        subject_factory=lambda organization: CONTRACTS[name](both, organization),
        allowed_actor=both.person,
        denied_actor=both.clinic.a.reception,
    )
    deferred = name in DEFERRED  # a deferred panel also proves that only its route loads it
    assert steps == (*SLOT_CONTRACT_STEPS, *(DEFERRED_PANEL_STEPS if deferred else ()))


def test_every_contribution_is_registered_by_name():
    from skeleton.service_api.inspection import app_slots

    from ..slots import contributions

    registered = {(item.slot, item.name) for item in app_slots()["med_nutrition"].contributions}
    assert {(item.slot, item.name) for item in contributions()} == registered
    # The card of the patient portal is external: its contract is in tests/test_portal_plan.py.
    assert {item.name for item in contributions()} == {*CONTRACTS, "med_nutrition.portal_plan"}


def test_the_clinical_highlight_is_hidden_from_another_archive_and_records_the_read(both):
    from skeleton.testing.slots import resolve_slot_for

    clinic = both.clinic
    patient, chart = _chart(both, clinic.org_a)
    _solo_patient, solo_chart = patient_with_chart(clinic, archive="solo")
    save_profile(clinic, clinic.a, clinic.a.solo, solo_chart.sysid)
    items = resolve_slot_for(
        "med_records.clinical_highlights",
        actor=clinic.a.nutritionist,
        organization=clinic.org_a,
        patient_id=_solo_patient.sysid,
        chart_id=solo_chart.sysid,
    )
    assert not [item for item in items if item.contribution.name == "med_nutrition.clinical"]
    items = resolve_slot_for(
        "med_records.clinical_highlights",
        actor=clinic.a.nutritionist,
        organization=clinic.org_a,
        patient_id=patient.sysid,
        chart_id=chart.sysid,
    )
    (mine,) = [item for item in items if item.contribution.name == "med_nutrition.clinical"]
    (highlight,) = mine.data
    assert highlight.value == "Vegetariano" and "Sem lactose" in highlight.detail
    rows = admin_trail(clinic, chart.sysid)  # the trail is for who manages the archive's access
    assert any(row.target_app == "med_nutrition" and row.via == "slot_med_nutrition_clinical" for row in rows)


def test_the_patient_in_turn_shows_the_weight_and_the_plan_that_ends(clinic, monkeypatch):
    """``med_scheduling.turn_highlights`` of the Medvita Core: the last weight as text, the plan about to end as a chip."""
    from datetime import timedelta

    from .. import slots
    from ..service_api import NutritionService
    from .helpers import clinic_day
    from .test_comparison import assess

    setup_workspace(clinic)
    patient, chart = patient_with_chart(clinic)
    values = {"request": None, "appointment_id": uuid4(), "patient_id": patient.sysid}
    with clinic.as_user(clinic.a.nutritionist) as actor:
        assert slots._turn(actor=actor, **values) is None
        info = assess(actor, chart, 10, (("weight_kg", 73), ("height_cm", 175)))
        (weight,) = slots._turn(actor=actor, **values)
        assert (weight.value, weight.tone) == ("73 kg", "neutral")
        for days, count in ((40, 1), (14, 2), (0, 2)):
            plan = SimpleNamespace(chart_id=chart.sysid, sysid=uuid4(), ends_on=clinic_day() + timedelta(days=days))
            status = SimpleNamespace(assessments=(info.header,), pregnancy=None, plan=plan)
            monkeypatch.setattr(NutritionService, "patient_status", lambda self, *, _found=status, **_values: _found)
            monkeypatch.setattr(slots, "record", lambda *_args, **_values: None)
            assert len(slots._turn(actor=actor, **values)) == count


def test_the_card_beside_the_draft_starts_continues_and_opens(both):
    """``med_records.encounter_draft_panels``: the assessment of the attendance, the last measure and the plan."""
    from datetime import timedelta

    from django.test import Client
    from django.urls import reverse

    from skeleton.testing.slots import render_slot_for

    from ..service_api import AssessmentService, PlanService
    from .helpers import clinic_day

    clinic = both.clinic
    actor_user = both.person
    subject = draft_subject(both, clinic.org_a)

    def card():
        return render_slot_for(
            "med_records.encounter_draft_panels", actor=actor_user, organization=clinic.org_a, **subject
        )

    start = reverse("med_nutrition:draft_assess", args=(clinic.a.pk, *subject.values()))
    new_plan = reverse("med_nutrition:plan_new", args=(clinic.a.pk, subject["chart_id"]))
    html = card()
    assert "Ainda não começou" in html and f'action="{start}"' in html and new_plan in html
    assert "Última medida" not in html and "Abrir Nutrição" in html
    client = Client()
    client.force_login(actor_user)
    opened = client.post(start)
    assert opened.status_code == 302
    html = card()
    assert "Em rascunho" in html and "Continuar" in html and opened["Location"] in html and start not in html
    from decimal import Decimal

    with clinic.as_user(actor_user) as actor:
        service = AssessmentService()
        header = service.of_encounter(actor=actor, chart_id=subject["chart_id"], encounter_id=subject["encounter_id"])
        info = service.set_measures(
            actor=actor,
            assessment_id=header.sysid,
            measures=(("weight_kg", Decimal("73")), ("height_cm", Decimal("165"))),
            expected_revision=header.revision,
        )
        service.finalize(actor=actor, assessment_id=header.sysid, expected_revision=info.header.revision)
        assert service.of_encounter(actor=actor, chart_id=subject["chart_id"], encounter_id=uuid4()) is None
        plan = PlanService().draft(
            actor=actor,
            chart_id=subject["chart_id"],
            kind="free",
            starts_on=clinic_day(),
            ends_on=clinic_day() + timedelta(days=5),
            idempotency_key="card",
        )
        plan = PlanService().add_meal(
            actor=actor,
            plan_id=plan.header.sysid,
            label="Almoço",
            free_text="Prato colorido.",
            expected_revision=plan.header.revision,
        )
        PlanService().finalize(actor=actor, plan_id=plan.header.sysid, expected_revision=plan.header.revision)
    html = card()
    assert "Finalizada" in html and "73 kg" in html and "Última medida" not in html  # the same measure, once
    assert plan.header.code in html and "Vence em" in html and new_plan not in html
    page = client.get(reverse("med_records:encounter_edit", args=(clinic.a.pk, subject["encounter_id"])))
    assert page.status_code == 200 and "Avaliação nutricional" in page.content.decode()
    tab = client.get(reverse("med_records:patient_section", args=(clinic.a.pk, subject["patient_id"])))
    address = reverse("med_nutrition:chart_plan_new", args=(clinic.a.pk, subject["patient_id"], subject["chart_id"]))
    assert address in tab.content.decode() and client.get(address)["Location"] == new_plan
    assert client.get(address.replace(str(subject["patient_id"]), str(uuid4()))).status_code == 404
    # "Antes de atender", on the appointment's page (medvita-core#462): the weight and the plan, each with its link.
    appointment = arrived_appointment(clinic, clinic.a, subject["patient_id"])
    reader = Client()
    reader.force_login(clinic.a.nutritionist)
    before = reader.get(reverse("med_scheduling:appointment-before", args=(clinic.a.pk, appointment.sysid)))
    text = before.content.decode()
    assert "Peso anterior" in text and "73 kg" in text and "Avaliação de" in text and "Plano vence em" in text
    assert reverse("med_nutrition:patient_section", args=(clinic.a.pk, subject["patient_id"])) in text
