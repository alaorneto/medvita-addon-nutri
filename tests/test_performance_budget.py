"""RNF-12: adding a food to a plan of 6 meals x 8 items answers within 300 ms (median of 20 runs).

Marked ``performance``: out of the common suite, run alone on the machine (``pytest -m performance``).
"""

from __future__ import annotations

import statistics
import time
from datetime import date
from decimal import Decimal

import pytest

pytestmark = pytest.mark.performance
BUDGET_SECONDS = 0.300


def test_adding_a_food_stays_within_the_budget(clinic):
    from applications.med_foods.service_api import CustomFoodInput, FoodService
    from applications.med_nutrition.service_api import PlanItemInput, PlanService
    from applications.med_nutrition.tests.helpers import patient_with_chart, setup_workspace

    setup_workspace(clinic)
    with clinic.as_user(clinic.a.admin) as admin:
        FoodService().setup(actor=admin, member_group_ids=(clinic.a.groups["professionals"],), idempotency_key="lib")
    _patient, chart = patient_with_chart(clinic, birth_date=date(1990, 1, 1), sex="female")
    service = PlanService()
    with clinic.as_user(clinic.a.nutritionist) as actor:
        foods = [
            FoodService().create_custom_food(
                actor=actor,
                data=CustomFoodInput(
                    name=f"Alimento {index}",
                    nutrients=(("energy_kcal", Decimal(100 + index)), ("protein_g", Decimal("3.5"))),
                ),
            )
            for index in range(8)
        ]
        info = service.draft(actor=actor, chart_id=chart.sysid, target_kcal=2000, idempotency_key="perf")
        for number in range(6):
            info = service.add_meal(
                actor=actor,
                plan_id=info.header.sysid,
                label=f"Refeição {number}",
                expected_revision=info.header.revision,
            )
        for meal in info.meals:
            for food in foods:
                info = service.add_item(
                    actor=actor,
                    plan_id=info.header.sysid,
                    meal_id=meal.sysid,
                    data=PlanItemInput(food.ref, Decimal("100")),
                    expected_revision=info.header.revision,
                )
        timings = []
        for number in range(20):
            started = time.perf_counter()
            info = service.add_item(
                actor=actor,
                plan_id=info.header.sysid,
                meal_id=info.meals[number % 6].sysid,
                data=PlanItemInput(foods[number % 8].ref, Decimal("50")),
                expected_revision=info.header.revision,
            )
            service.totals(actor=actor, plan_id=info.header.sysid)
            timings.append(time.perf_counter() - started)
    median = statistics.median(timings)
    print(f"RNF-12 add_item + totals: median {median * 1000:.0f} ms, max {max(timings) * 1000:.0f} ms")
    assert median <= BUDGET_SECONDS, f"median {median * 1000:.0f} ms over the {BUDGET_SECONDS * 1000:.0f} ms budget"
