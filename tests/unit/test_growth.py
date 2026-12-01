"""WHO growth z-scores: the official tables (SHA-256), the published SD values and the SISVAN classes."""

from __future__ import annotations

import hashlib
from decimal import Decimal

import pytest

from applications.med_nutrition.calc.growth import TABLES, classify, indicators_for, percentile, zscore
from applications.med_nutrition.calc.registry import FormulaError

from .cases import read_cases


def _sums() -> dict[str, str]:
    lines = (TABLES / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    return dict(line.split(";") for line in lines if line)


def test_the_tables_are_the_official_files():
    sums = _sums()
    assert len(sums) == 18
    for name, digest in sums.items():
        assert hashlib.sha256((TABLES / name).read_bytes()).hexdigest() == digest, f"{name} differs from the WHO file"


def test_a_tampered_table_fails_the_check():
    original = (TABLES / "wfa_boys_0_5.csv").read_bytes()
    tampered = original.replace(b"0;0.3487;3.3464;0.14602", b"0;0.3487;3.3465;0.14602")
    assert tampered != original
    assert hashlib.sha256(tampered).hexdigest() != _sums()["wfa_boys_0_5.csv"]


def test_the_sd_values_published_by_the_who_give_their_z_with_two_decimals():
    rows = read_cases("growth.who_zscore")
    assert len(rows) >= 100
    for row in rows:
        z = zscore(
            row["indicator"],
            sex=row["sex"],
            value=Decimal(row["value"]),
            age_days=int(row["age_days"]) if row["age_days"] else None,
            length_cm=Decimal(row["length_cm"]) if row["length_cm"] else None,
        )
        assert abs(z - Decimal(row["expected"])) < Decimal("0.01"), (row, z)


def test_median_is_zero_and_percentile_fifty():
    z = zscore("weight_for_age", sex="male", age_days=0, value=Decimal("3.3464"))
    assert z == 0 and percentile(z) == Decimal("50.0")
    assert percentile(Decimal("-2")) == Decimal("2.3")


def test_outside_the_tables_is_refused():
    with pytest.raises(FormulaError):
        zscore("head_circumference_for_age", sex="male", age_days=4000, value=Decimal("50"))
    with pytest.raises(FormulaError):
        zscore("weight_for_length", sex="male", length_cm=Decimal("120"), value=Decimal("20"))
    with pytest.raises(FormulaError):
        zscore("bmi_for_age", sex="unknown", age_days=100, value=Decimal("15"))


@pytest.mark.parametrize(
    ("indicator", "z", "months", "code"),
    [
        ("bmi_for_age", "-3.01", 30, "severe_thinness"),
        ("bmi_for_age", "-3", 30, "thinness"),
        ("bmi_for_age", "-2", 30, "normal"),
        ("bmi_for_age", "1", 30, "normal"),
        ("bmi_for_age", "1.01", 30, "overweight_risk"),
        ("bmi_for_age", "1.01", 120, "overweight"),
        ("bmi_for_age", "3.5", 120, "severe_obesity"),
        ("weight_for_age", "2", 12, "adequate_weight"),
        ("weight_for_age", "2.01", 12, "high_weight"),
        ("height_for_age", "-2.01", 12, "low_height"),
        ("height_for_age", "5", 12, "adequate_height"),
    ],
)
def test_sisvan_classes(indicator, z, months, code):
    assert classify(indicator, Decimal(z), age_months=months)[0] == code


def test_indicators_by_age():
    assert indicators_for(12, height_cm=Decimal("75")) == (
        "weight_for_age",
        "bmi_for_age",
        "height_for_age",
        "head_circumference_for_age",
        "weight_for_length",
    )
    assert indicators_for(150) == ("bmi_for_age", "height_for_age")
    assert indicators_for(240) == ()
