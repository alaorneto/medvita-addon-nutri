"""Every clinical read of the Nutri goes to the chart's read trail, with its origin and without content (#44)."""

from __future__ import annotations

from dataclasses import fields
from datetime import date, timedelta
from decimal import Decimal

from django.test import Client
from django.urls import reverse
from django.utils import timezone

from applications.med_foods.service_api import CustomFoodInput, FoodService
from applications.med_records.service_api import AccessLogEntry

from ..service_api import (
    AssessmentService,
    PlanItemInput,
    PlanService,
    PregnancyInput,
    PregnancyService,
    PrescriptionItemInput,
    PrescriptionService,
    SurveyItemInput,
    SurveyService,
)
from .helpers import admin_trail, load_scope_catalog, patient_with_chart, setup_workspace


def test_each_clinical_read_is_in_the_trail_with_its_origin(clinic):
    load_scope_catalog()
    setup_workspace(clinic)
    with clinic.as_user(clinic.a.admin) as admin:
        FoodService().setup(actor=admin, member_group_ids=(clinic.a.groups["professionals"],), idempotency_key="lib")
    patient, chart = patient_with_chart(clinic, birth_date=date(1992, 3, 1), sex="female")
    with clinic.as_user(clinic.a.nutritionist) as actor:
        food = FoodService().create_custom_food(
            actor=actor, data=CustomFoodInput(name="Arroz", nutrients=(("energy_kcal", Decimal("128")),))
        )
        assessment = AssessmentService().start(actor=actor, chart_id=chart.sysid, idempotency_key="a")
        assessment = AssessmentService().set_measures(
            actor=actor,
            assessment_id=assessment.header.sysid,
            measures=(("weight_kg", Decimal("60")), ("height_cm", Decimal("165"))),
            expected_revision=assessment.header.revision,
        )
        AssessmentService().finalize(
            actor=actor, assessment_id=assessment.header.sysid, expected_revision=assessment.header.revision
        )
        survey = SurveyService().start(actor=actor, chart_id=chart.sysid, kind="recall_24h", idempotency_key="s")
        SurveyService().add_item(
            actor=actor,
            survey_id=survey.header.sysid,
            data=SurveyItemInput(food.ref, Decimal("100")),
            expected_revision=survey.header.revision,
        )
        plan = PlanService().draft(actor=actor, chart_id=chart.sysid, idempotency_key="p")
        plan = PlanService().add_meal(
            actor=actor, plan_id=plan.header.sysid, label="Almoço", expected_revision=plan.header.revision
        )
        PlanService().add_item(
            actor=actor,
            plan_id=plan.header.sysid,
            meal_id=plan.meals[0].sysid,
            data=PlanItemInput(food.ref, Decimal("100")),
            expected_revision=plan.header.revision,
        )
        pregnancy = PregnancyService().start(
            actor=actor,
            chart_id=chart.sysid,
            data=PregnancyInput(Decimal("58"), Decimal("162"), lmp_date=timezone.localdate() - timedelta(weeks=10)),
            idempotency_key="g",
        )
    with clinic.as_user(clinic.a.doctor) as actor:
        prescription = PrescriptionService().draft(actor=actor, chart_id=chart.sysid, idempotency_key="r")
        PrescriptionService().add_item(
            actor=actor,
            prescription_id=prescription.header.sysid,
            data=PrescriptionItemInput(
                category="vitamins", display_name="D", formula=(("vitamin_d3", Decimal("25"), "mcg"),)
            ),
            expected_revision=prescription.header.revision,
        )
    nutritionist = Client()
    nutritionist.force_login(clinic.a.nutritionist)
    pages = {
        "page_med_nutrition_assessment": reverse(
            "med_nutrition:assessment", args=(clinic.a.pk, assessment.header.sysid)
        ),
        "page_med_nutrition_survey": reverse("med_nutrition:survey", args=(clinic.a.pk, survey.header.sysid)),
        "page_med_nutrition_plan": reverse("med_nutrition:plan", args=(clinic.a.pk, plan.header.sysid)),
        "page_med_nutrition_prescription": reverse(
            "med_nutrition:prescription", args=(clinic.a.pk, prescription.header.sysid)
        ),
        "page_med_nutrition_pregnancy": reverse("med_nutrition:pregnancy", args=(clinic.a.pk, chart.sysid)),
        "page_med_nutrition_patient_section": reverse(
            "med_nutrition:patient_section", args=(clinic.a.pk, patient.sysid)
        ),
        "page_med_nutrition_evolution": reverse("med_nutrition:evolution_chart", args=(clinic.a.pk, chart.sysid)),
    }
    # The Core keeps one line per person, action, target and request origin in 5 minutes (``via`` is not in the
    # key): the lists and the evolution point at the same rows as the pages, so another person opens them.
    doctor = Client()
    doctor.force_login(clinic.a.doctor)
    for via, address in pages.items():
        client = (
            doctor if via in ("page_med_nutrition_evolution", "page_med_nutrition_patient_section") else nutritionist
        )
        assert client.get(address).status_code == 200, address
    # The patient header: the pregnancy highlight.
    with clinic.as_user(clinic.a.nutritionist) as actor:
        from ..slots import _status

        assert _status(request=None, actor=actor, patient_id=patient.sysid)
    # A denied read writes nothing.
    reception = Client()
    reception.force_login(clinic.a.reception)
    assert reception.get(pages["page_med_nutrition_plan"]).status_code == 404
    rows = admin_trail(clinic, chart.sysid, page_size=100)
    nutri = [row for row in rows if row.target_app == "med_nutrition"]
    seen = {(row.via, row.target_table) for row in nutri}
    expected = {
        ("page_med_nutrition_assessment", "med_nutrition.assessment"),
        ("page_med_nutrition_survey", "med_nutrition.dietarysurvey"),
        ("page_med_nutrition_plan", "med_nutrition.mealplan"),
        ("page_med_nutrition_prescription", "med_nutrition.supplementprescription"),
        ("page_med_nutrition_pregnancy", "med_nutrition.pregnancyfollowup"),
        ("page_med_nutrition_patient_section", "med_nutrition.assessment"),
        ("page_med_nutrition_patient_section", "med_nutrition.dietarysurvey"),
        ("page_med_nutrition_patient_section", "med_nutrition.mealplan"),
        ("page_med_nutrition_patient_section", "med_nutrition.supplementprescription"),
        ("slot_med_nutrition_status", "med_nutrition.pregnancyfollowup"),
    }
    assert expected <= seen, expected - seen
    assert {row.target_id for row in nutri if row.via == "page_med_nutrition_pregnancy"} == {pregnancy.sysid}
    # The evolution reads the same latest assessment the doctor saw in the list a moment before: one line.
    doctor_reads = {(row.target_table, row.target_id) for row in nutri if row.actor_id == clinic.a.doctor.pk}
    assert ("med_nutrition.assessment", assessment.header.sysid) in doctor_reads
    assert not [row for row in rows if row.actor_id == clinic.a.reception.pk]
    # The line of the trail carries no clinical content: only who, what table, which row, when and how.
    assert {item.name for item in fields(AccessLogEntry)} <= {
        "sysid",
        "actor_id",
        "action",
        "target_table",
        "target_id",
        "at",
        "origin",
        "client_id",
        "target_app",
        "via",
        "target_app_name",
        "target_table_label",
    }


def test_a_target_already_recorded_in_the_request_does_not_reach_the_core_again(clinic):
    """The Core keeps one line per person, action, target and origin, whatever the ``via`` (#81): the second
    call for the same target in one request would write nothing, so it is answered by the app."""
    from unittest import mock
    from uuid import uuid4

    from applications.med_records.service_api import RecordsService

    from ..trail import record

    chart, first, second = uuid4(), uuid4(), uuid4()
    with clinic.as_user(clinic.a.nutritionist) as actor, mock.patch.object(RecordsService, "record_read") as core:
        record(actor, chart_id=chart, table="assessment", target_id=first, via="slot_med_nutrition_status")
        record(actor, chart_id=chart, table="assessment", target_id=first, via="page_med_nutrition_patient_section")
        record(actor, chart_id=chart, table="mealplan", target_id=first, via="page_med_nutrition_patient_section")
        record(actor, chart_id=chart, table="assessment", target_id=second, via="page_med_nutrition_patient_section")
    targets = [(call.kwargs["target_table"], call.kwargs["target_id"]) for call in core.call_args_list]
    assert targets == [
        ("med_nutrition.assessment", first),
        ("med_nutrition.mealplan", first),
        ("med_nutrition.assessment", second),
    ]
