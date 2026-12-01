"""Ingredients of supplements, upper limits by age, dose alerts and the council scope of an item (no database)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from applications.med_nutrition.calc.supplements import (
    IngredientError,
    check_ingredients,
    daily_amount,
    dose_alerts,
    ingredients,
)
from applications.med_nutrition.council import EVERYTHING, NOTHING, CouncilScope, item_allowed


def test_the_ingredients_are_those_of_the_scope_catalog():
    from pathlib import Path

    catalog = Path(__file__).resolve().parents[2] / "med_nutrition" / "refdata" / "scope_catalog_v1.csv"
    codes = {
        line.split(";")[1]
        for line in catalog.read_text(encoding="utf-8").splitlines()
        if line.startswith("ingredient;")
    }
    assert set(ingredients()) == codes


def test_check_ingredients():
    clean = check_ingredients((("vitamin_d3", Decimal("50"), "mcg"), ("calcium", "500", "mg")))
    assert clean == (("vitamin_d3", Decimal("50"), "mcg"), ("calcium", Decimal("500"), "mg"))
    for values, reason in (
        ((("unobtainium", Decimal(1), "mg"),), "unknown"),
        ((("iron", Decimal(1), "mcg"),), "unit"),
        ((("iron", Decimal(0), "mg"),), "amount"),
        ((("iron", Decimal(1), "mg"), ("iron", Decimal(2), "mg")), "repeated"),
        ((), "empty"),
    ):
        with pytest.raises(IngredientError) as refused:
            check_ingredients(values)
        assert refused.value.reason == reason


def test_ul_by_age_band():
    vitamin_d = ingredients()["vitamin_d3"]
    assert (vitamin_d.ul(30), vitamin_d.ul(60), vitamin_d.ul(400)) == (Decimal(63), Decimal(75), Decimal(100))
    assert vitamin_d.ul(6) is None  # no UL for infants here
    assert ingredients()["creatine"].ul(400) is None


def test_dose_alerts_add_up_the_items():
    assert daily_amount(Decimal("50"), Decimal("2"), 1) == Decimal("100")
    exactly = (
        ("a", (("vitamin_d3", Decimal("50"), "mcg"),), Decimal("1"), 1),
        ("b", (("vitamin_d3", Decimal("25"), "mcg"), ("iron", Decimal("14"), "mg")), Decimal("2"), 1),
    )
    assert dose_alerts(exactly, age_months=400) == ()  # 100 mcg is the adult UL itself, not above it
    above = (
        ("a", (("vitamin_d3", Decimal("50"), "mcg"),), Decimal("1"), 1),
        ("b", (("vitamin_d3", Decimal("25"), "mcg"), ("iron", Decimal("14"), "mg")), Decimal("3"), 1),
    )
    (alert,) = dose_alerts(above, age_months=400)  # iron 42 mg stays below 45
    assert (alert.key, alert.ingredient, alert.daily, alert.ul, alert.unit) == (
        "a",
        "vitamin_d3",
        Decimal("125"),
        Decimal(100),
        "mcg",
    )
    (child,) = dose_alerts(exactly, age_months=30)  # 63 mcg from 1 to 3 years
    assert child.ul == Decimal(63)
    assert dose_alerts((("d", (("creatine", Decimal("50"), "g"),), Decimal("1"), 3),), age_months=400) == ()


SCOPES = {
    "crm": CouncilScope("crm", "CRM 1/SP", True, EVERYTHING, True),
    "crn": CouncilScope(
        "crn",
        "CRN 1/SP",
        True,
        tuple(
            (kind, codes)
            for kind, codes in (
                ("supplement_category", ("vitamins",)),
                ("product_type", ("compounded",)),
                ("ingredient", ("vitamin_d3",)),
                ("phytotherapic", ()),
                ("lab_marker", ()),
                ("lab_panel", ()),
            )
        ),
        False,
    ),
    "none": CouncilScope("", "", False, NOTHING, False),
}


@pytest.mark.parametrize(
    ("council", "category", "kind", "codes", "allowed"),
    [
        ("crm", "injectable", "compounded", ("vitamin_b12",), True),
        ("crn", "injectable", "compounded", ("vitamin_d3",), False),  # RN-07
        ("crn", "vitamins", "compounded", ("vitamin_d3",), True),
        ("crn", "vitamins", "commercial", ("vitamin_d3",), False),  # product type not selected
        ("crn", "vitamins", "compounded", ("vitamin_d3", "iron"), False),  # one ingredient not selected
        ("crn", "minerals", "compounded", ("vitamin_d3",), False),
        ("none", "vitamins", "compounded", ("vitamin_d3",), False),
    ],
)
def test_council_scope_by_category(council, category, kind, codes, allowed):
    assert item_allowed(SCOPES[council], category=category, kind=kind, ingredients=codes) is allowed
