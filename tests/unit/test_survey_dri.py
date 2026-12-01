"""Grams per day of a survey item (the frequency questionnaire) and the comparison with the DRI (no database)."""

from __future__ import annotations

import hashlib
from decimal import Decimal
from pathlib import Path

import pytest

from applications.med_nutrition.calc import dri
from applications.med_nutrition.calc.intake import IntakeError, daily_grams, item_grams

REFDATA = Path(dri.DRI_FILE).parent


def test_the_files_read_in_memory_match_their_sha256():
    lines = (REFDATA / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    sums = dict(line.split(";") for line in lines if line)
    assert set(sums) == {"mets_v1.csv", "dri_v1.csv", "allergen_synonyms_v1.csv", "supplement_ingredients_v1.csv"}
    for name, digest in sums.items():
        assert hashlib.sha256((REFDATA / name).read_bytes()).hexdigest() == digest, f"{name} changed without a version"


@pytest.mark.parametrize(
    ("grams", "times", "period", "expected"),
    [
        (Decimal("150"), 1, "day", Decimal("150")),
        (Decimal("150"), 2, "day", Decimal("300")),
        (Decimal("140"), 3, "week", Decimal("60")),
        (Decimal("300"), 1, "month", Decimal("10")),
        (Decimal("100"), 1, "week", Decimal("100") / 7),
    ],
)
def test_ffq_daily_mean(grams, times, period, expected):
    assert daily_grams(grams, times, period) == expected


def test_item_grams_by_measure_or_grams():
    assert item_grams(Decimal("2"), Decimal("25.5")) == Decimal("51.0")
    assert item_grams(Decimal("80")) == Decimal("80")
    for quantity, measure, field in ((Decimal(0), None, "quantity"), (Decimal(1), Decimal(0), "measure")):
        with pytest.raises(IntakeError) as refused:
            item_grams(quantity, measure)
        assert refused.value.field == field
    with pytest.raises(IntakeError):
        daily_grams(Decimal(10), 1, "year")
    with pytest.raises(IntakeError):
        daily_grams(Decimal(10), 0, "day")


def test_every_row_is_well_formed_and_covers_each_age_once():
    rows = dri.table()
    assert len(rows) > 400
    for row in rows:
        assert row.sex in ("any", "male", "female") and row.stage in dri.STAGES
        assert row.age_from_months < row.age_to_months
        assert any(value is not None for value in (row.ear, row.rda, row.ai, row.ul, row.cdrr))
        if row.ear is not None and row.rda is not None:
            assert row.ear <= row.rda, row
        if row.ul is not None:
            assert (row.rda or row.ai or Decimal(0)) <= row.ul, row
    for nutrient in dri.nutrients():
        for sex in ("male", "female"):
            for months in (0, 7, 30, 100, 150, 200, 300, 500, 700, 900):
                assert dri.reference(nutrient, sex=sex, age_months=months) is not None or nutrient == "fiber_g"


@pytest.mark.parametrize(
    ("nutrient", "sex", "months", "stage", "intake", "status"),
    [
        ("iron_mg", "female", 360, "", "7", dri.INADEQUATE),  # EAR 8.1
        ("iron_mg", "female", 360, "", "12", dri.ATTENTION),  # RDA 18
        ("iron_mg", "female", 360, "", "20", dri.ADEQUATE),
        ("iron_mg", "female", 360, "", "50", dri.ABOVE_UL),  # UL 45
        ("iron_mg", "female", 360, "pregnancy", "20", dri.INADEQUATE),  # EAR 22 in pregnancy
        ("iron_mg", "male", 360, "", "9", dri.ADEQUATE),  # RDA 8
        ("calcium_mg", "female", 720, "", "1100", dri.ATTENTION),  # 51-70: EAR 1000, RDA 1200
        ("calcium_mg", "male", 720, "", "1100", dri.ADEQUATE),  # 51-70: RDA 1000
        ("potassium_mg", "female", 360, "", "2000", dri.AI_BELOW),  # AI only: no diagnosis
        ("potassium_mg", "female", 360, "", "2700", dri.AI_REACHED),
        ("sodium_mg", "male", 360, "", "3000", dri.ABOVE_CDRR),
        ("fiber_g", "male", 3, "", "5", dri.NO_REFERENCE),  # no reference for infants
        ("iron_mg", "female", 130, "pregnancy", "30", dri.NO_REFERENCE),  # pregnant below 14
        ("vitamin_c_mg", "unknown", 360, "", "90", dri.NO_REFERENCE),  # adult without sex
    ],
)
def test_status_by_profile(nutrient, sex, months, stage, intake, status):
    found = {
        item.nutrient: item
        for item in dri.compare({nutrient: Decimal(intake)}, sex=sex, age_months=months, stage=stage)
    }
    assert found[nutrient].status == status


def test_pregnancy_changes_the_reference():
    plain = dri.reference("folate_dfe_mcg", sex="female", age_months=360)
    pregnant = dri.reference("folate_dfe_mcg", sex="female", age_months=360, stage="pregnancy")
    assert (plain.rda, pregnant.rda) == (Decimal(400), Decimal(600))
    with pytest.raises(ValueError):
        dri.reference("folate_dfe_mcg", sex="female", age_months=360, stage="menopause")


def test_an_unknown_or_incomplete_nutrient_is_never_a_deficit():
    found = {
        item.nutrient: item
        for item in dri.compare(
            {"iron_mg": Decimal("2"), "zinc_mg": Decimal("60")},
            sex="female",
            age_months=360,
            incomplete=("iron_mg", "zinc_mg"),
        )
    }
    assert found["iron_mg"].status == dri.INCOMPLETE  # a partial total below the EAR says nothing
    assert found["zinc_mg"].status == dri.ABOVE_UL  # a partial total above the UL is certainly above
    assert found["vitamin_c_mg"].status == dri.INCOMPLETE and found["vitamin_c_mg"].intake is None
    assert not {item.status for item in found.values() if item.intake is None} & dri.DEFICITS
    assert found["zinc_mg"].percent == 750  # 60 of the RDA 8
