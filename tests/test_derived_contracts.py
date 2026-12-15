"""The core's derived access contract for the Nutri's derived tables (#36: the item of a meal is the 3-hop table).

As in the Medvita Core's suite, the rows the chain needs from the Core (patient, archive, chart) are written
here, outside the app packages, in the kit's fixture context: an app's own tests may only use the other apps'
service APIs. This proves the derivation of the core (``authorized_queryset``); the conjunction with the chart
is proven by ``test_policies_conjunction.py`` and ``test_isolation_matrix.py``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from itertools import count

import pytest

from skeleton.testing.applications import open_app
from skeleton.testing.derived import assert_derived_access_contract
from skeleton.testing.service_api import build_service_scenario

NUMBERS = count(1)
AT = datetime(2026, 3, 1, 12, tzinfo=UTC)


def _chart(organization, owner):
    from applications.med_patients.models import Patient, PatientRegistry
    from applications.med_records.models import Archive, PatientChart

    number = next(NUMBERS)
    registry = PatientRegistry(organization=organization, owner=owner, visibility="private", name=f"R{number}")
    registry.save()
    patient = Patient(
        organization=organization, registry=registry, code=f"P{number:06d}", full_name="Paciente Fictícia"
    )
    patient.save()
    archive = Archive(organization=organization, owner=owner, visibility="private", name=f"Arq {number}")
    archive.save()
    chart = PatientChart(organization=organization, archive=archive, patient=patient, opened_at=AT)
    chart.save()
    return chart


def _clinical(workspace):
    chart = _chart(workspace.organization, workspace.owner)
    return {
        "organization": workspace.organization,
        "workspace": workspace,
        "chart": chart,
        "archive_id": chart.archive_id,
        "patient_id": chart.patient_id,
    }


def make_workspace(*, organization, owner):
    from applications.med_nutrition.models import NutritionWorkspace

    workspace = NutritionWorkspace(
        organization=organization, owner=owner, visibility="private", name=f"N{next(NUMBERS)}"
    )
    workspace.save()
    return workspace


def make_plan(workspace):
    from applications.med_nutrition.models import MealPlan

    plan = MealPlan(
        **_clinical(workspace),
        code=f"P{next(NUMBERS):08d}",
        author=workspace.owner,
        sex="female",
        age_months=400,
    )
    plan.save()
    return plan


def make_meal(workspace, plan=None):
    from applications.med_nutrition.models import Meal

    plan = plan or make_plan(workspace)
    meal = Meal(organization=plan.organization, plan=plan, label="Almoço", position=1)
    meal.save()
    return meal


PHOTO = {
    "food_ref": "c:00000000-0000-0000-0000-000000000001",
    "food_name": "Arroz",
    "source_code": "custom",
    "source_version": "r1",
    "nutrients_per_100g": {"energy_kcal": "128"},
    "quantity": Decimal("100"),
    "grams": Decimal("100"),
}


def make_item(workspace):
    from applications.med_nutrition.models import MealItem

    meal = make_meal(workspace)
    item = MealItem(organization=meal.organization, meal=meal, plan=meal.plan, position=1, **PHOTO)
    item.save()
    return item


def make_substitute(workspace):
    from applications.med_nutrition.models import MealItemSubstitute

    item = make_item(workspace)
    substitute = MealItemSubstitute(organization=item.organization, item=item, plan=item.plan, basis="kcal", **PHOTO)
    substitute.save()
    return substitute


def make_survey_item(workspace):
    from applications.med_nutrition.models import DietarySurvey, DietarySurveyItem

    survey = DietarySurvey(
        **_clinical(workspace),
        code=f"I{next(NUMBERS):08d}",
        kind="recall_24h",
        surveyed_at=AT,
        author=workspace.owner,
        sex="female",
        age_months=400,
    )
    survey.save()
    item = DietarySurveyItem(organization=survey.organization, survey=survey, position=1, **PHOTO)
    item.save()
    return item


def make_prescription_item(workspace):
    from applications.med_nutrition.models import PrescriptionItem, SupplementPrescription

    prescription = SupplementPrescription(
        **_clinical(workspace), code=f"S{next(NUMBERS):08d}", author=workspace.owner, age_months=400
    )
    prescription.save()
    item = PrescriptionItem(
        organization=prescription.organization,
        prescription=prescription,
        position=1,
        category="vitamins",
        kind="compounded",
        display_name="D",
        formula=[{"code": "vitamin_d3", "amount": "25", "unit": "mcg"}],
        quantity=Decimal(1),
        unit_label="cápsula",
    )
    item.save()
    return item


def make_photo(workspace):
    from uuid import uuid4

    from applications.med_nutrition.models import EvolutionPhoto

    photo = EvolutionPhoto(
        **_clinical(workspace), attachment_id=uuid4(), pose="front", taken_on=AT.date(), author=workspace.owner
    )
    photo.save()
    return photo


def make_periodization(workspace):
    from applications.med_nutrition.models import TrainingPeriodization

    row = TrainingPeriodization(**_clinical(workspace), title="Ciclo", author=workspace.owner)
    row.save()
    return row


def make_phase(workspace):
    from applications.med_nutrition.models import TrainingPhase

    periodization = make_periodization(workspace)
    phase = TrainingPhase(
        organization=periodization.organization,
        periodization=periodization,
        label="Base",
        kind="preparation",
        starts_on=AT.date(),
        ends_on=AT.date(),
    )
    phase.save()
    return phase


TABLES = {
    "evolutionphoto": ("EvolutionPhoto", make_photo),
    "trainingperiodization": ("TrainingPeriodization", make_periodization),
    "trainingphase": ("TrainingPhase", make_phase),
    "mealplan": ("MealPlan", make_plan),
    "meal": ("Meal", make_meal),
    "mealitem": ("MealItem", make_item),  # workspace → plan → meal → item: three hops
    "mealitemsubstitute": ("MealItemSubstitute", make_substitute),
    "dietarysurveyitem": ("DietarySurveyItem", make_survey_item),
    "prescriptionitem": ("PrescriptionItem", make_prescription_item),
}


@pytest.mark.parametrize("table", sorted(TABLES))
def test_nutri_tables_follow_the_workspace(skeleton_db, table):
    from applications.med_nutrition import models

    for label in ("med_patients", "med_scheduling", "med_records", "med_finance", "med_foods", "med_nutrition"):
        open_app(label)
    name, make_child = TABLES[table]
    model = getattr(models, name)
    scenario = build_service_scenario(model, slug=f"nutri-derived-{table}")
    assert_derived_access_contract(
        child_model=model, make_anchor=make_workspace, make_child=make_child, scenario=scenario
    )
