"""Model work of the meal plans: the in-memory snapshot, copies, the seal payload and the canonical text.

Called by ``service_api.py``, which authorizes first through ``policies.py``; nothing here checks
permissions. Every read of a plan's children goes by the plan (one query per table), so a plan of
any size costs the same few queries.
"""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

from .calc.meals import ItemSnapshot, MealSnapshot, PlanSnapshot
from .models import Meal, MealItem, MealItemSubstitute, MealPlan

HUNDRED = Decimal(100)


def meals_of(plan: MealPlan) -> list[Meal]:
    return list(Meal.objects.filter(plan=plan).order_by("position", "sysid"))


def items_of(plan: MealPlan) -> list[MealItem]:
    return list(MealItem.objects.filter(plan=plan).order_by("position", "sysid"))


def substitutes_of(plan: MealPlan) -> list[MealItemSubstitute]:
    return list(MealItemSubstitute.objects.filter(plan=plan).order_by("created_at", "sysid"))


def nutrients(row: Any) -> tuple[tuple[str, Decimal], ...]:
    return tuple((code, Decimal(value)) for code, value in sorted(row.nutrients_per_100g.items()))


def snapshot(plan: MealPlan, meals: list[Meal] | None = None, items: list[MealItem] | None = None) -> PlanSnapshot:
    meals = meals if meals is not None else meals_of(plan)
    items = items if items is not None else items_of(plan)
    by_meal: dict[Any, list[MealItem]] = {}
    for item in items:
        by_meal.setdefault(item.meal_id, []).append(item)
    return PlanSnapshot(
        tuple(
            MealSnapshot(
                str(meal.pk),
                meal.label,
                tuple(
                    ItemSnapshot(str(item.pk), item.food_name, item.grams, nutrients(item), item.group_code)
                    for item in by_meal.get(meal.pk, [])
                ),
            )
            for meal in meals
        )
    )


def targets(plan: MealPlan) -> dict[str, Decimal]:
    found = {code: Decimal(value) for code, value in plan.target_macros.items()}
    if plan.target_kcal:
        found["energy_kcal"] = Decimal(plan.target_kcal)
    return found


def next_position(model: type, **filters: Any) -> int:
    last = model.objects.filter(**filters).order_by("-position").values_list("position", flat=True).first()
    return (last or 0) + 1


def touch(plan: MealPlan) -> None:
    """Move the plan's revision: every change of a child is a change of the plan (CAS of the document)."""
    plan.save(update_fields={"updated_at"})


def copy_children(source: MealPlan, target: MealPlan) -> None:
    """Copy the meals, items and substitutes of ``source`` into ``target``, photographs as they are."""
    items = items_of(source)
    substitutes = substitutes_of(source)
    for meal in meals_of(source):
        new_meal = Meal(
            organization_id=target.organization_id,
            plan=target,
            label=meal.label,
            time=meal.time,
            position=meal.position,
            free_text=meal.free_text,
        )
        new_meal.save()
        for item in (row for row in items if row.meal_id == meal.pk):
            copy_item(item, new_meal, target, substitutes=[row for row in substitutes if row.item_id == item.pk])


def copy_item(item: MealItem, meal: Meal, plan: MealPlan, *, position: int | None = None, substitutes=()) -> MealItem:
    new_item = MealItem(
        organization_id=plan.organization_id,
        meal=meal,
        plan=plan,
        position=item.position if position is None else position,
        **{name: getattr(item, name) for name in PHOTO_FIELDS},
        group_code=item.group_code,
        note=item.note,
        source_mismatch=item.source_mismatch,
    )
    new_item.save()
    for substitute in substitutes:
        MealItemSubstitute(
            organization_id=plan.organization_id,
            item=new_item,
            plan=plan,
            basis=substitute.basis,
            **{name: getattr(substitute, name) for name in PHOTO_FIELDS},
        ).save()
    return new_item


PHOTO_FIELDS = (
    "food_ref",
    "food_name",
    "source_code",
    "source_version",
    "nutrients_per_100g",
    "measure_key",
    "measure_label",
    "measure_grams",
    "quantity",
    "grams",
)


def _photo(row: Any) -> tuple[Any, ...]:
    return (
        row.food_ref,
        row.food_name,
        row.source_code,
        row.source_version,
        json.dumps(row.nutrients_per_100g, sort_keys=True),
        row.measure_label,
        str(row.measure_grams) if row.measure_grams is not None else "",
        str(row.quantity),
        str(row.grams),
    )


def seal_payload(plan: MealPlan) -> dict[str, Any]:
    """What the seal covers besides the plan's own seal fields: meals, items and substitutes."""
    return {
        "chart": str(plan.chart_id),
        "patient": str(plan.patient_id),
        "author": str(plan.author_id),
        "meals": [
            (str(meal.pk), meal.position, meal.label, str(meal.time or ""), meal.free_text) for meal in meals_of(plan)
        ],
        "items": [(str(item.meal_id), item.position, *_photo(item), item.note) for item in items_of(plan)],
        "substitutes": [(str(row.item_id), row.basis, *_photo(row)) for row in substitutes_of(plan)],
    }


def document_to_replace(plan: MealPlan) -> Any:
    """The document of the nearest plan this one replaces, going back through the corrections; ``None`` without one.

    Called with an authorized plan: the plans it replaces are of the same chart."""
    seen = {plan.pk}
    previous = plan.supersedes
    while previous is not None and previous.pk not in seen:
        if previous.document_id is not None:
            return previous.document_id
        seen.add(previous.pk)
        previous = previous.supersedes
    return None


def _number(value: Decimal | None) -> str:
    """A decimal for the canonical text: no exponent, no trailing zeros, comma as separator."""
    if value is None:
        return ""
    text = format(Decimal(value).normalize(), "f")
    return text.replace(".", ",")


def meal_plan_text(plan: MealPlan) -> str:
    """The canonical text of a finalized plan for the chart's document: the same plan, byte for byte the same text.

    The patient reads it, so only what is eaten and when: labels, foods, measures, what may be swapped and the
    guidance (#105). Never the targets, the internal note, a date of issue or anything of the moment.
    """
    lines = [f"Plano alimentar {plan.code}"]
    if plan.title:
        lines.append(plan.title)
    start = plan.starts_on.strftime("%d/%m/%Y") if plan.starts_on else ""
    end = plan.ends_on.strftime("%d/%m/%Y") if plan.ends_on else ""
    if start:
        lines.append(f"De {start} até {end}" if end else f"A partir de {start}")
    elif end:
        lines.append(f"Até {end}")
    items = items_of(plan)
    substitutes = substitutes_of(plan)
    for meal in meals_of(plan):
        lines.append("")
        lines.append(meal.label + (f" ({meal.time.strftime('%H:%M')})" if meal.time else ""))
        if meal.free_text:
            lines.extend(meal.free_text.strip().splitlines())
        for item in (row for row in items if row.meal_id == meal.pk):
            lines.append(f"- {item.food_name}: {_amount(item)}" + (f". {item.note}" if item.note else ""))
            for row in (row for row in substitutes if row.item_id == item.pk):
                lines.append(f"  ou {row.food_name}: {_amount(row)}")
    if plan.patient_guidance:
        lines.append("")
        lines.append("Orientações")
        lines.extend(plan.patient_guidance.strip().splitlines())
    return "\n".join(line.rstrip() for line in lines) + "\n"


def _amount(row: Any) -> str:
    return amount_text(row.quantity, row.measure_label, row.grams)


def amount_text(quantity: Decimal, measure_label: str, grams: Decimal) -> str:
    """ "2 Fatia (50 g)" or "80 g": how an amount is read, in the document and in the pages."""
    rounded = Decimal(grams).quantize(Decimal(1))
    if measure_label:
        return f"{_number(quantity)} {measure_label} ({rounded} g)"
    return f"{rounded} g"
