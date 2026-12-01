"""Dados de demonstração do Medvita Nutri: pacientes fictícios com avaliação, inquérito e plano alimentar.

Tudo passa pelos serviços públicos (do Core e daqui), como faria uma pessoa pelas telas: nada é gravado
direto no banco, e nenhum dado é real (nomes da lista abaixo, sem CPF, sem contato, datas de
nascimento fixas). Serve para uma homologação ou uma demonstração; nunca entra num pacote.

Uso, numa instância com a organização já configurada (espaço da nutrição, biblioteca de alimentos e
arquivo clínico compartilhado):

    python tools/demo_data.py --organization <sysid> --reception <e-mail> --professional <e-mail> [--patients 3]

A recepção cadastra os pacientes; o profissional (com acesso ao arquivo compartilhado) abre os
prontuários e registra o resto.
"""

from __future__ import annotations

import argparse
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import NAMESPACE_URL, uuid5

# Nomes inventados para a demonstração; qualquer semelhança é coincidência.
NAMES = (
    "Aurora Demonstração Lima",
    "Bento Exemplo Rocha",
    "Celina Fictícia Prado",
    "Davi Modelo Teixeira",
    "Elisa Amostra Nunes",
    "Fábio Teste Moreira",
)
BIRTH_DATES = (
    date(1985, 3, 14),
    date(1979, 11, 2),
    date(1992, 6, 21),
    date(2001, 1, 9),
    date(1968, 8, 30),
    date(1995, 4, 5),
)
SEXES = ("female", "male", "female", "male", "female", "male")
FOODS = (
    (
        "Pão integral (demo)",
        (("energy_kcal", "250"), ("protein_g", "9"), ("carbohydrate_g", "45")),
        "50",
        "Fatia dupla",
    ),
    ("Ovo cozido (demo)", (("energy_kcal", "146"), ("protein_g", "13"), ("lipid_g", "10")), "50", "Unidade"),
    ("Arroz integral (demo)", (("energy_kcal", "124"), ("protein_g", "2.6"), ("carbohydrate_g", "26")), None, ""),
    ("Feijão carioca (demo)", (("energy_kcal", "76"), ("protein_g", "4.8"), ("carbohydrate_g", "14")), None, ""),
    ("Frango grelhado (demo)", (("energy_kcal", "159"), ("protein_g", "32"), ("lipid_g", "2.5")), None, ""),
)


def _key(*parts: Any) -> str:
    """A stable idempotency key: running the script twice creates nothing new."""
    return uuid5(NAMESPACE_URL, "medvita-nutri-demo:" + ":".join(str(part) for part in parts)).hex


def build(as_reception: Any, as_professional: Any, *, archive_id: Any, patients: int = 3) -> list[dict[str, Any]]:
    """Create ``patients`` fictitious patients with a finalized assessment, a recall and a finalized plan.

    ``as_reception`` and ``as_professional`` return a context manager that enters the organization as that
    person and yields the actor (each service call runs as the person of its context).
    """
    from applications.med_patients.service_api import PatientInput, PatientService

    if not 1 <= patients <= len(NAMES):
        raise ValueError(f"patients: 1 to {len(NAMES)}")
    foods = []
    with as_professional() as professional:
        foods = _foods(professional)
    created = []
    for index in range(patients):
        with as_reception() as reception:
            patient = PatientService().create(
                actor=reception,
                data=PatientInput(full_name=NAMES[index], birth_date=BIRTH_DATES[index], sex=SEXES[index]),
                idempotency_key=_key("patient", index),
            )
        with as_professional() as professional:
            created.append(_clinical(professional, patient, foods, index, archive_id))
    return created


def _foods(professional: Any) -> list[Any]:
    from applications.med_foods.service_api import CustomFoodInput, FoodService

    foods = []
    for name, nutrients, serving, label in FOODS:
        foods.append(
            FoodService().create_custom_food(
                actor=professional,
                data=CustomFoodInput(
                    name=name,
                    nutrients=tuple((code, Decimal(value)) for code, value in nutrients),
                    serving_grams=Decimal(serving) if serving else None,
                    serving_label=label,
                ),
                idempotency_key=_key("food", name),
            )
        )
    return foods


def _clinical(professional: Any, patient: Any, foods: list[Any], index: int, archive_id: Any) -> dict[str, Any]:
    from applications.med_nutrition.service_api import (
        AssessmentService,
        PlanItemInput,
        PlanService,
        SurveyItemInput,
        SurveyService,
    )
    from applications.med_records.service_api import RecordsService

    chart = RecordsService().open_chart(actor=professional, patient_id=patient.sysid, archive_id=archive_id)
    assessments = AssessmentService()
    info = assessments.start(actor=professional, chart_id=chart.sysid, idempotency_key=_key("assessment", index))
    if info.writable:
        info = assessments.set_measures(
            actor=professional,
            assessment_id=info.header.sysid,
            measures=(("weight_kg", Decimal(62 + 4 * index)), ("height_cm", Decimal(160 + 3 * index))),
            expected_revision=info.header.revision,
        )
        info = assessments.set_energy(
            actor=professional,
            assessment_id=info.header.sysid,
            bmr_formula="bmr.mifflin_st_jeor",
            activity_factor=Decimal("1.375"),
            target_kcal=1800 + 100 * index,
            expected_revision=info.header.revision,
        )
        info = assessments.finalize(
            actor=professional, assessment_id=info.header.sysid, expected_revision=info.header.revision
        ).assessment
    survey = SurveyService().start(
        actor=professional, chart_id=chart.sysid, kind="recall_24h", idempotency_key=_key("survey", index)
    )
    if survey.writable and not survey.items:
        for food in foods[:3]:
            survey = SurveyService().add_item(
                actor=professional,
                survey_id=survey.header.sysid,
                data=SurveyItemInput(food.ref, Decimal("100")),
                expected_revision=survey.header.revision,
            )
    plans = PlanService()
    plan = plans.draft(
        actor=professional,
        chart_id=chart.sysid,
        title="Plano de demonstração",
        energy_assessment_id=info.energy.sysid if info.energy else None,
        idempotency_key=_key("plan", index),
    )
    if plan.writable and not plan.meals:
        for label in ("Café da manhã", "Almoço"):
            plan = plans.add_meal(
                actor=professional, plan_id=plan.header.sysid, label=label, expected_revision=plan.header.revision
            )
        for meal, food, quantity, measure in (
            (plan.meals[0].sysid, foods[0], Decimal("1"), "serving"),
            (plan.meals[0].sysid, foods[1], Decimal("1"), "serving"),
            (plan.meals[1].sysid, foods[2], Decimal("150"), ""),
            (plan.meals[1].sysid, foods[3], Decimal("100"), ""),
            (plan.meals[1].sysid, foods[4], Decimal("120"), ""),
        ):
            plan = plans.add_item(
                actor=professional,
                plan_id=plan.header.sysid,
                meal_id=meal,
                data=PlanItemInput(food.ref, quantity, measure),
                expected_revision=plan.header.revision,
            )
        plan = plans.finalize(actor=professional, plan_id=plan.header.sysid, expected_revision=plan.header.revision)
    return {"patient": patient.sysid, "chart": chart.sysid, "plan": plan.header.code}


def main() -> None:  # pragma: no cover - a command line wrapper around build()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--organization", required=True)
    parser.add_argument("--reception", required=True)
    parser.add_argument("--professional", required=True)
    parser.add_argument("--patients", type=int, default=3)
    args = parser.parse_args()

    import django

    django.setup()
    from django.contrib.auth import get_user_model
    from django.db import transaction

    from applications.med_records.service_api import RecordsService
    from skeleton.tenancy.context import system_context
    from skeleton.tenancy.models import Organization
    from skeleton.testing.service_api import acting_as

    with system_context(reason="demo-data:lookup"):
        organization = Organization.objects.get(pk=args.organization)
        users = get_user_model().objects
        reception, professional = users.get(email=args.reception), users.get(email=args.professional)
    with acting_as(professional, organization, source="demo-data") as actor:
        archives = [item for item in RecordsService().archives(actor=actor) if item.kind == "shared"]
    with transaction.atomic():
        rows = build(
            lambda: acting_as(reception, organization, source="demo-data"),
            lambda: acting_as(professional, organization, source="demo-data"),
            archive_id=archives[0].sysid,
            patients=args.patients,
        )
    for row in rows:
        print(row["plan"])


if __name__ == "__main__":  # pragma: no cover
    main()
