"""Basal metabolic rate, METs, total energy expenditure and pregnancy (no database)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

import applications.med_nutrition.calc  # noqa: F401 - registers every formula
from applications.med_nutrition.calc.energy import breakdown, mets_catalog
from applications.med_nutrition.calc.pregnancy import ENERGY, expected_gain, gain_target, gestational_age
from applications.med_nutrition.calc.registry import FormulaError, available, get

from .cases import read_cases

BMR = [
    "bmr.harris_benedict_1919",
    "bmr.harris_benedict_1984",
    "bmr.mifflin_st_jeor",
    "bmr.cunningham",
    "bmr.katch_mcardle",
    "bmr.fao_who_2001",
    "bmr.iom_eer_2005",
]


@pytest.mark.parametrize("code", BMR)
def test_bmr_cases(code):
    rows = read_cases(code)
    assert len(rows) >= 5
    for row in rows:
        assert abs(get(code).evaluate(row) - Decimal(row["expected"])) <= Decimal("0.1"), (code, row)
    assert not get(code).checked


def test_lean_mass_formulas_need_the_lean_mass_and_eer_needs_an_adult():
    values = {"sex": "female", "age_months": 30 * 12, "weight_kg": "60", "height_cm": "165"}
    found = {item.spec.code: item for item in available("bmr", values)}
    assert not found["bmr.cunningham"].available and "massa magra" in found["bmr.cunningham"].reason
    assert found["bmr.mifflin_st_jeor"].available
    assert not found["bmr.iom_eer_2005"].available  # without the activity level
    young = {**values, "age_months": 15 * 12}
    assert not {item.spec.code: item for item in available("bmr", young)}["bmr.mifflin_st_jeor"].available
    assert {item.spec.code: item for item in available("bmr", young)}["bmr.fao_who_2001"].available


def test_rn03_the_four_parts_add_up():
    parts = breakdown(
        bmr=Decimal("1500"),
        activity_factor=Decimal("1.2"),
        weight_kg=Decimal("70"),
        activities=[(Decimal("3.5"), Decimal("60"), Decimal("7"))],
        adjustments=[Decimal("340")],
    )
    assert parts.bmr_with_activity_kcal == Decimal("1800")
    assert parts.activities_kcal == Decimal("245")  # 3.5 × 70 × 1 h × 7 ÷ 7
    assert parts.adjustments_kcal == Decimal("340")
    assert parts.tee_kcal == Decimal("2385")
    with pytest.raises(FormulaError):
        breakdown(bmr=Decimal(1500), activity_factor=Decimal(1), weight_kg=None, activities=[(1, 1, 1)], adjustments=[])


def test_mets_catalog():
    catalog = mets_catalog()
    assert len(catalog) >= 20 and len({item.code for item in catalog}) == len(catalog)
    assert all(Decimal("0.9") <= item.met <= Decimal(20) for item in catalog)


def test_gestational_age_by_lmp_and_by_ultrasound():
    by_lmp = gestational_age(on=date(2026, 6, 1), lmp=date(2026, 1, 5))
    assert (by_lmp.days, by_lmp.weeks, by_lmp.trimester, str(by_lmp)) == (147, 21, "t2", "21s0d")
    by_us = gestational_age(
        on=date(2026, 6, 1), lmp=date(2026, 1, 5), ultrasound_date=date(2026, 3, 2), ultrasound_weeks=Decimal(8)
    )
    assert by_us.days == 56 + 91 and by_us.trimester == "t2"
    assert gestational_age(on=date(2026, 3, 1), lmp=date(2026, 1, 5)).trimester == "t1"
    assert gestational_age(on=date(2026, 9, 1), lmp=date(2026, 1, 5)).trimester == "t3"
    with pytest.raises(FormulaError):
        gestational_age(on=date(2026, 1, 1), lmp=date(2026, 6, 1))
    with pytest.raises(FormulaError):
        gestational_age(on=date(2026, 1, 1))


@pytest.mark.parametrize(
    ("bmi", "twins", "expected"),
    [
        ("17", False, ("underweight", "12.5", "18")),
        ("18.5", False, ("normal", "11.5", "16")),
        ("27", False, ("overweight", "7", "11.5")),
        ("31", False, ("obesity", "5", "9")),
        ("22", True, ("normal", "17", "25")),
        ("32", True, ("obesity", "11", "19")),
    ],
)
def test_rn04_iom_ranges(bmi, twins, expected):
    target = gain_target(Decimal(bmi), twins=twins)
    assert (target.bmi_class, target.total_low, target.total_high) == (
        expected[0],
        Decimal(expected[1]),
        Decimal(expected[2]),
    )


def test_iom_twins_below_18_5_has_no_recommendation_and_expected_gain_grows():
    assert gain_target(Decimal("17"), twins=True) is None
    target = gain_target(Decimal("22"))
    assert expected_gain(target, 13) == (Decimal("0.5"), Decimal("2.0"))
    assert expected_gain(target, 40) == (Decimal("10.0"), Decimal("15.5"))  # 0.5 + 0.35 × 27 = 9.95, half even
    assert [ENERGY.evaluate({"trimester": trimester}) for trimester in ("t1", "t2", "t3")] == [0, 340, 452]
