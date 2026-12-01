"""The registry of versioned formulas and the reference cases of the anthropometry (no database)."""

from __future__ import annotations

from decimal import Decimal

import pytest

import applications.med_nutrition.calc  # noqa: F401 - registers every formula
from applications.med_nutrition.calc.anthropometry import MeasureError, bmi_classification, check_measure
from applications.med_nutrition.calc.body_composition import compose
from applications.med_nutrition.calc.registry import FormulaError, all_specs, available, get, register

from .cases import read_cases

PROTOCOLS = [
    "bodycomp.jp3_male",
    "bodycomp.jp3_female",
    "bodycomp.jp7",
    "bodycomp.durnin_womersley",
    "bodycomp.faulkner",
    "bodycomp.petroski_male",
    "bodycomp.petroski_female",
]


def test_a_repeated_version_is_refused_and_get_returns_the_newest():
    spec = get("bmi.quetelet")
    with pytest.raises(ValueError, match="new version"):
        register(spec)
    assert get("bmi.quetelet", 1) is spec
    with pytest.raises(KeyError):
        get("bmr.unknown")


def test_every_formula_cites_its_source_and_the_unchecked_are_marked():
    for spec in all_specs():
        assert spec.citation and spec.label
    unchecked = {spec.code for spec in all_specs() if not spec.checked}
    assert {*PROTOCOLS, "fat.siri", "fat.brozek"} <= unchecked
    assert get("growth.who_zscore").checked  # the official WHO tables, checked by SHA-256


def test_bmi_cases():
    for row in read_cases("bmi.quetelet"):
        assert get("bmi.quetelet").evaluate(row).quantize(Decimal("0.01")) == Decimal(row["expected"]), row


@pytest.mark.parametrize("code", PROTOCOLS)
def test_body_composition_cases(code):
    rows = read_cases(code)
    assert len(rows) >= 5
    for row in rows:
        result = compose(code, row)
        assert abs(result.fat_percent - Decimal(row["expected"])) <= Decimal("0.1"), (code, row, result)
        assert result.protocol_version == 1 and not result.checked


def test_a_missing_skinfold_or_age_makes_the_protocol_unavailable():
    values = {"sex": "male", "age_months": 30 * 12, "skinfold_chest_mm": "10", "skinfold_abdominal_mm": "20"}
    found = {item.spec.code: item for item in available("density", values)}
    assert not found["bodycomp.jp3_male"].available and "coxa" in found["bodycomp.jp3_male"].reason
    assert "outro sexo" in found["bodycomp.jp3_female"].reason
    with pytest.raises(FormulaError):
        compose("bodycomp.jp3_male", values)
    old = {**values, "skinfold_thigh_mm": "15", "age_months": 70 * 12}
    assert "18 a 61" in {item.spec.code: item for item in available("density", old)}["bodycomp.jp3_male"].reason
    result = compose("bodycomp.jp3_male", {**values, "skinfold_thigh_mm": "15", "weight_kg": "80"})
    assert result.fat_mass_kg + result.lean_mass_kg == Decimal("80.0")


@pytest.mark.parametrize(
    ("code", "value", "reason"),
    [
        ("weight_kg", "0.2", "out_of_range"),
        ("height_cm", "261", "out_of_range"),
        ("skinfold_triceps_mm", "81", "out_of_range"),
        ("weight_kg", "abc", "not_a_number"),
        ("pulse", "1", "unknown"),
        ("weight_kg", "70.123", "out_of_range"),
    ],
)
def test_measure_ranges(code, value, reason):
    with pytest.raises(MeasureError) as error:
        check_measure(code, value)
    assert error.value.reason == reason
    assert check_measure("weight_kg", "70,5") == Decimal("70.5")


def test_rn01_adult_cutoffs_and_the_switch_at_228_months():
    assert bmi_classification(age_months=228, sex="female", bmi=Decimal("24.9")).code == "normal"
    assert bmi_classification(age_months=400, sex="male", bmi=Decimal("25")).code == "overweight"
    assert bmi_classification(age_months=400, sex="male", bmi=Decimal("40")).code == "obesity_3"
    assert bmi_classification(age_months=400, sex="male", bmi=Decimal("18.4")).code == "underweight"
    young = bmi_classification(age_months=227, sex="female", bmi=Decimal("21.4"))
    assert young.regime == "who_zscore" and young.zscore is not None and young.code == "normal"
