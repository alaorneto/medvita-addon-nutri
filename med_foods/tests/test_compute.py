"""The pure calculation of the food app (no database)."""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

import pytest

from ..compute import ComputeError, ItemInput, fold, grams_for_energy, parse_ref, per_100g, sum_items


def item(grams, **nutrients):
    return ItemInput(Decimal(grams), {code: Decimal(value) for code, value in nutrients.items()})


def test_sum_of_two_items():
    totals = sum_items([item("150", energy_kcal="128", protein_g="2.5"), item("80", energy_kcal="76", protein_g="4.8")])
    assert totals.get("energy_kcal") == Decimal("252.8")  # 192 + 60.8
    assert totals.get("protein_g") == Decimal("7.59")  # 3.75 + 3.84
    assert totals.rounded("energy_kcal") == Decimal("253")
    assert totals.rounded("protein_g") == Decimal("7.6")
    assert "energy_kcal" not in totals.incomplete and "fiber_g" in totals.incomplete


def test_a_missing_nutrient_marks_the_total_incomplete_and_is_never_zero():
    totals = sum_items([item("100", energy_kcal="100", fiber_g="2"), item("100", energy_kcal="50")])
    assert totals.get("fiber_g") == Decimal("2")
    assert "fiber_g" in totals.incomplete and "energy_kcal" not in totals.incomplete
    assert totals.get("iron_mg") is None and "iron_mg" in totals.incomplete


def test_empty_list_has_no_total_and_nothing_incomplete():
    totals = sum_items([])
    assert totals.values == () and totals.incomplete == frozenset()


@pytest.mark.parametrize("grams", ["0", "-1"])
def test_non_positive_grams_are_refused(grams):
    with pytest.raises(ComputeError):
        sum_items([item(grams, energy_kcal="100")])


def test_rounding_is_half_even_on_output_only():
    totals = sum_items([item("50", protein_g="0.25")])  # 0.125 g
    assert totals.get("protein_g") == Decimal("0.125")
    assert totals.rounded("protein_g") == Decimal("0.1")
    assert sum_items([item("100", protein_g="0.35")]).rounded("protein_g") == Decimal("0.4")


def test_label_per_serving_to_100g_and_energy_substitution():
    values = per_100g({"energy_kcal": Decimal("120"), "sodium_mg": Decimal("95")}, Decimal("30"))
    assert values == {"energy_kcal": Decimal("400"), "sodium_mg": Decimal("316.6666666666666666666666667")}
    with pytest.raises(ComputeError):
        per_100g({"energy_kcal": Decimal(1)}, Decimal(0))
    assert grams_for_energy(Decimal("150"), Decimal("300")) == Decimal("50")
    with pytest.raises(ComputeError):
        grams_for_energy(Decimal("150"), Decimal("0"))


def test_food_reference():
    sysid = uuid4()
    assert str(parse_ref(f"g:{sysid}")) == f"g:{sysid}"
    assert parse_ref(f"c:{sysid}").is_global is False
    for bad in ("x:1", f"g:{sysid}x", "", None, f"G {sysid}"):
        with pytest.raises(ComputeError):
            parse_ref(bad)


def test_fold():
    assert fold("  Feijão   CARIOCA, cozido ") == "feijao carioca, cozido"
