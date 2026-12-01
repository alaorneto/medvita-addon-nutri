"""Model work of the dietary surveys: totals from the photographed items and the seal payload. Called by
``service_api.py``, which authorizes first through ``policies.py``; nothing here checks permissions."""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

from applications.med_foods.service_api import ItemInput, sum_items

from .calc.intake import daily_grams
from .models import DietarySurvey, DietarySurveyItem


def items_of(row: DietarySurvey) -> list[DietarySurveyItem]:
    return list(DietarySurveyItem.objects.filter(survey=row).order_by("position", "sysid"))


def item_daily_grams(item: DietarySurveyItem) -> Decimal:
    return daily_grams(item.grams, item.times, item.period)


def nutrients_of(item: DietarySurveyItem) -> dict[str, Decimal]:
    return {code: Decimal(value) for code, value in item.nutrients_per_100g.items()}


def refresh_totals(row: DietarySurvey) -> None:
    """Recompute the daily totals from the photographs (never from the food table) and save the survey.

    The save always happens: every change of an item moves the survey's revision (CAS of the document).
    """
    items = items_of(row)
    totals = sum_items(ItemInput(item_daily_grams(item), nutrients_of(item)) for item in items)
    row.totals = {code: str(value) for code, value in totals.values}
    row.incomplete = sorted(totals.incomplete)
    row.save(update_fields={"totals", "incomplete"})


def next_position(row: DietarySurvey) -> int:
    last = DietarySurveyItem.objects.filter(survey=row).order_by("-position").values_list("position", flat=True).first()
    return (last or 0) + 1


def seal_payload(row: DietarySurvey) -> dict[str, Any]:
    """What the seal covers besides the survey's own seal fields: every photographed item."""
    return {
        "chart": str(row.chart_id),
        "patient": str(row.patient_id),
        "author": str(row.author_id),
        "items": [
            (
                item.position,
                item.meal,
                item.food_ref,
                item.food_name,
                item.source_code,
                item.source_version,
                json.dumps(item.nutrients_per_100g, sort_keys=True),
                item.measure_label,
                str(item.measure_grams) if item.measure_grams is not None else "",
                str(item.quantity),
                str(item.grams),
                item.times,
                item.period,
            )
            for item in items_of(row)
        ],
    }
