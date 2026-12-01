"""A consultation from end to end (#45): appointment → arrived → assessment from the appointment → summary in the
encounter → plan with the targets of the energy expenditure → substitutes → plan issued as a document → encounter
signed → every seal verified. Prerequisites of the Core only through its public services."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from django.test import Client
from django.urls import reverse


def test_consultation_from_appointment_to_signed_encounter_and_issued_plan(clinic):
    from applications.med_foods.service_api import CustomFoodInput, FoodService
    from applications.med_nutrition.service_api import AssessmentService, PlanItemInput, PlanService
    from applications.med_nutrition.tests.helpers import arrived_appointment, patient_with_chart, setup_workspace
    from applications.med_records.service_api import RecordsService

    setup_workspace(clinic)
    with clinic.as_user(clinic.a.admin) as admin:
        FoodService().setup(actor=admin, member_group_ids=(clinic.a.groups["professionals"],), idempotency_key="lib")
    patient, chart = patient_with_chart(clinic, birth_date=date(1988, 8, 8), sex="female")
    appointment = arrived_appointment(clinic, clinic.a, patient.sysid)

    # The nutritionist opens the assessment from the appointment (the action of the schedule's slot).
    client = Client()
    client.force_login(clinic.a.nutritionist)
    opened = client.post(reverse("med_nutrition:appointment_assess", args=(clinic.a.pk, appointment.sysid)))
    assert opened.status_code == 302
    assessment_id = opened["Location"].rstrip("/").split("/")[-2]

    assessments, plans, records = AssessmentService(), PlanService(), RecordsService()
    with clinic.as_user(clinic.a.nutritionist) as actor:
        info = assessments.assessment(actor=actor, assessment_id=assessment_id)
        assert info.encounter_id is not None
        info = assessments.set_measures(
            actor=actor,
            assessment_id=assessment_id,
            measures=(("weight_kg", Decimal("68")), ("height_cm", Decimal("163")), ("waist_cm", Decimal("80"))),
            expected_revision=info.header.revision,
        )
        info = assessments.set_energy(
            actor=actor,
            assessment_id=assessment_id,
            bmr_formula="bmr.mifflin_st_jeor",
            activity_factor=Decimal("1.55"),
            clinical_adjustments=(("deficit", -400, "Déficit para perda de peso"),),
            target_kcal=1700,
            target_macros=(("protein_g", 95), ("carbohydrate_g", 200), ("lipid_g", 55)),
            expected_revision=info.header.revision,
        )
        finalized = assessments.finalize(
            actor=actor, assessment_id=assessment_id, expected_revision=info.header.revision
        )
        assert finalized.assessment.sealed and finalized.summary_saved, finalized.summary_reason

        foods = {
            name: FoodService().create_custom_food(
                actor=actor,
                data=CustomFoodInput(
                    name=name,
                    group_code="",
                    nutrients=nutrients,
                    serving_grams=serving,
                    serving_label="Porção" if serving else "",
                ),
            )
            for name, nutrients, serving in (
                ("Pão integral", (("energy_kcal", Decimal("250")), ("protein_g", Decimal("9"))), Decimal("50")),
                ("Ovo cozido", (("energy_kcal", Decimal("146")), ("protein_g", Decimal("13"))), Decimal("50")),
                ("Arroz integral", (("energy_kcal", Decimal("124")), ("protein_g", Decimal("2.6"))), None),
                ("Feijão carioca", (("energy_kcal", Decimal("76")), ("protein_g", Decimal("4.8"))), None),
                ("Tapioca", (("energy_kcal", Decimal("240")),), Decimal("50")),
            )
        }
        plan = plans.draft(
            actor=actor,
            chart_id=chart.sysid,
            title="Plano de reeducação",
            energy_assessment_id=finalized.assessment.energy.sysid,
            idempotency_key="plan-1",
        )
        assert plan.target_kcal == 1700 and dict(plan.target_macros)["protein_g"] == 95
        for label in ("Café da manhã", "Almoço"):
            plan = plans.add_meal(
                actor=actor, plan_id=plan.header.sysid, label=label, expected_revision=plan.header.revision
            )
        breakfast, lunch = (meal.sysid for meal in plan.meals)
        for meal, name, quantity, measure in (
            (breakfast, "Pão integral", Decimal("2"), "serving"),
            (breakfast, "Ovo cozido", Decimal("1"), "serving"),
            (lunch, "Arroz integral", Decimal("150"), ""),
            (lunch, "Feijão carioca", Decimal("100"), ""),
        ):
            plan = plans.add_item(
                actor=actor,
                plan_id=plan.header.sysid,
                meal_id=meal,
                data=PlanItemInput(foods[name].ref, quantity, measure),
                expected_revision=plan.header.revision,
            )
        bread = plan.meals[0].items[0]
        (tapioca,) = plans.suggest_substitutes(
            actor=actor, plan_id=plan.header.sysid, item_id=bread.sysid, basis="kcal", query="tapioca"
        )
        plan = plans.add_substitute(
            actor=actor,
            plan_id=plan.header.sysid,
            item_id=bread.sysid,
            data=PlanItemInput(tapioca.ref, tapioca.quantity, tapioca.measure_key),
            basis="kcal",
            expected_revision=plan.header.revision,
        )
        totals = plans.totals(actor=actor, plan_id=plan.header.sysid)
        assert dict(totals.day)["energy_kcal"] == Decimal("250") + Decimal("73") + Decimal("186") + Decimal("76")
        plan = plans.finalize(actor=actor, plan_id=plan.header.sysid, expected_revision=plan.header.revision)
        plan = plans.issue_document(actor=actor, plan_id=plan.header.sysid)

        encounter = records.encounter(actor=actor, encounter_id=finalized.assessment.encounter_id).header
        signed = records.sign_encounter(actor=actor, encounter_id=encounter.sysid, expected_revision=encounter.revision)
        assert signed.header.signed
        assert records.verify_encounter(actor=actor, encounter_id=encounter.sysid).valid
        assert records.verify_document(actor=actor, document_id=plan.document_id).valid
        again = plans.plan(actor=actor, plan_id=plan.header.sysid)
        assert again.sealed and again.seal_digest == plan.seal_digest
        assert (
            assessments.assessment(actor=actor, assessment_id=assessment_id).seal_digest
            == finalized.assessment.seal_digest
        )


def test_demo_data_is_fictitious_and_idempotent(clinic):
    import importlib.util
    from pathlib import Path

    from applications.med_foods.service_api import FoodService
    from applications.med_nutrition.tests.helpers import setup_workspace

    spec = importlib.util.spec_from_file_location(
        "demo_data", Path(__file__).resolve().parents[1] / "tools" / "demo_data.py"
    )
    demo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(demo)
    setup_workspace(clinic)
    with clinic.as_user(clinic.a.admin) as admin:
        FoodService().setup(actor=admin, member_group_ids=(clinic.a.groups["professionals"],), idempotency_key="lib")

    def run():
        return demo.build(
            lambda: clinic.as_user(clinic.a.reception),
            lambda: clinic.as_user(clinic.a.nutritionist),
            archive_id=clinic.a.shared_archive,
            patients=2,
        )

    first = run()
    assert [row["plan"] for row in first] == [row["plan"] for row in run()]  # the same keys create nothing new
    from applications.med_patients.service_api import PatientService

    with clinic.as_user(clinic.a.reception) as actor:
        names = {PatientService().get(actor=actor, patient_id=row["patient"]).full_name for row in first}
    assert names <= set(demo.NAMES) and all("Demonstração" in name or "Exemplo" in name for name in names)
