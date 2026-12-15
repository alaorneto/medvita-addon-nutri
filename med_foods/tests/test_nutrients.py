"""The nutrient registry and the storable vector (no database)."""

from decimal import Decimal

import pytest

from ..nutrients import CODES, NutrientError, canonical, clean_vector, read_vector


def test_every_code_has_a_known_unit_and_decimals():
    from ..nutrients import NUTRIENTS

    assert len(CODES) == len(set(CODES))
    for nutrient in NUTRIENTS:
        assert nutrient.unit in ("g", "mg", "mcg", "kcal")
        assert 0 <= nutrient.decimals <= 2
        assert nutrient.code.endswith(f"_{nutrient.unit}")


def test_clean_vector_keeps_known_codes_as_canonical_text():
    vector = clean_vector({"energy_kcal": Decimal("120.50"), "protein_g": "3,2", "fiber_g": None, "lipid_g": 0})
    assert vector == {"energy_kcal": "120.5", "protein_g": "3.2", "lipid_g": "0"}
    assert read_vector(vector) == {"energy_kcal": Decimal("120.5"), "protein_g": Decimal("3.2"), "lipid_g": Decimal(0)}


@pytest.mark.parametrize(
    ("values", "reason"),
    [
        ({"vitamin_x": "1"}, "unknown"),
        ({"protein_g": "-0.1"}, "negative"),
        ({"protein_g": "abc"}, "not_a_number"),
        ({"protein_g": 1.5}, "not_a_number"),
        ({"protein_g": "NaN"}, "not_a_number"),
        ({"protein_g": "101.5"}, "too_large"),
        ({"energy_kcal": "911"}, "too_large"),
        ((("protein_g", "1"), ("protein_g", "2")), "repeated"),
    ],
)
def test_clean_vector_refuses(values, reason):
    with pytest.raises(NutrientError) as error:
        clean_vector(values)
    assert error.value.reason == reason


def test_unknown_stays_unknown_and_never_zero():
    assert clean_vector({"protein_g": ""}) == {}
    assert read_vector({"protein_g": "1", "retired_code_mg": "3"}) == {"protein_g": Decimal(1)}


def test_canonical_has_no_exponent():
    assert canonical(Decimal("1E+2")) == "100"
    assert canonical(Decimal("0.000")) == "0"
    assert canonical(Decimal("12.3400")) == "12.34"
