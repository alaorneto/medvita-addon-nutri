"""Plan totals, alerts of allergies and restrictions, and substitutes (no database)."""

from __future__ import annotations

from decimal import Decimal

from applications.med_nutrition.calc.meals import (
    ItemSnapshot,
    MealSnapshot,
    PlanSnapshot,
    alerts,
    fold,
    groups_of,
    plan_totals,
)
from applications.med_nutrition.calc.substitutions import Candidate, suggest

RICE = (("carbohydrate_g", Decimal("28")), ("energy_kcal", Decimal("128")), ("protein_g", Decimal("2.5")))
MILK = (("energy_kcal", Decimal("61")), ("lipid_g", Decimal("3.2")), ("protein_g", Decimal("3.2")))
BREAD = (("energy_kcal", Decimal("300")),)


def plan(*meals):
    return PlanSnapshot(tuple(MealSnapshot(f"m{index}", label, items) for index, (label, items) in enumerate(meals)))


def item(key, name, grams, nutrients, group=""):
    return ItemSnapshot(key, name, Decimal(grams), nutrients, group)


def test_plan_totals_per_meal_per_day_and_targets():
    snapshot = plan(
        ("Café da manhã", (item("i1", "Leite integral", 200, MILK), item("i2", "Pão francês", 50, BREAD))),
        ("Almoço", (item("i3", "Arroz cozido", 150, RICE),)),
    )
    found = plan_totals(snapshot, {"energy_kcal": Decimal(1000), "protein_g": Decimal(20)})
    day = dict(found.day)
    assert day["energy_kcal"] == Decimal("122") + Decimal("150") + Decimal("192")
    assert dict(found.meals[0].values)["energy_kcal"] == Decimal("272")
    assert found.meals[0].incomplete == frozenset({"lipid_g", "protein_g"})  # bread has neither
    assert "carbohydrate_g" in found.incomplete and "energy_kcal" not in found.incomplete
    assert dict(found.target_percent) == {"energy_kcal": Decimal("46.4"), "protein_g": Decimal("50.8")}
    share = dict(found.energy_share)
    # protein 10.15 g × 4, carbohydrate 42 g × 4, lipid 6.4 g × 9 → 40.6 + 168 + 57.6 = 266.2 kcal
    assert share == {"carbohydrate_g": Decimal("63.1"), "lipid_g": Decimal("21.6"), "protein_g": Decimal("15.3")}


def test_empty_plan_has_no_totals():
    found = plan_totals(plan(("Ceia", ())), {"energy_kcal": Decimal(2000)})
    assert found.day == () and found.target_percent == () and found.energy_share == ()


def test_fold_and_allergy_groups():
    assert fold("Pão-de-Queijo, ASSADO") == "pao de queijo assado"
    assert set(groups_of("Leite de vaca")) == {"milk"}
    assert set(groups_of("APLV")) == {"milk"}
    assert set(groups_of("Camarão")) == {"crustaceans"}
    assert set(groups_of("Doença celíaca")) == {"gluten"}
    assert groups_of("Dipirona") == ()


def test_milk_allergy_alerts_and_severity():
    snapshot = plan(
        ("Café da manhã", (item("i1", "Leite, de vaca, integral", 200, MILK), item("i2", "Banana prata", 100, ()))),
        ("Lanche", (item("i3", "Queijo, minas, frescal", 30, ()), item("i4", "Pão de forma integral", 50, ()))),
    )
    found = alerts(snapshot, allergies=(("Leite", "severe"),), restrictions=("gluten",))
    by_item = {alert.item_key: alert for alert in found}
    assert by_item["i1"].serious and by_item["i1"].kind == "allergy" and by_item["i3"].group == "milk"
    assert "i2" not in by_item
    assert by_item["i4"].kind == "restriction" and not by_item["i4"].serious
    assert found[0].serious  # serious first
    mild = alerts(snapshot, allergies=(("Leite", "mild"),))
    assert mild and not any(alert.serious for alert in mild)
    unknown = alerts(snapshot, allergies=(("Lactose", "unknown"),))
    assert all(alert.serious for alert in unknown)
    # A word inside another is not a match: "ovo" is not in "Ovomaltine"-like words.
    assert not alerts(plan(("Lanche", (item("i9", "Ovomaltine em pó", 20, ()),))), allergies=(("Ovo", "severe"),))


def test_substitutes_by_group_within_ten_percent_and_measures():
    candidates = (
        Candidate("g:1", "Macarrão cozido", "cereals", Decimal("102"), (("m1", "Escumadeira", Decimal("45")),)),
        Candidate("g:2", "Batata cozida", "cereals", Decimal("52")),
        Candidate("g:3", "Farofa", "cereals", Decimal("400"), (("m3", "Colher de sopa", Decimal("15")),)),
        Candidate("g:4", "Sem energia", "cereals", None),
    )
    found = {item.ref: item for item in suggest(target_kcal=Decimal("192"), candidates=candidates)}
    # 192 kcal of pasta: 188 g = 4.2 escumadeiras → 4 × 45 g = 180 g = 183.6 kcal (−4.4 %, kept)
    assert (found["g:1"].quantity, found["g:1"].grams, found["g:1"].kcal) == (
        Decimal("4.0"),
        Decimal("180.0"),
        Decimal("184"),
    )
    assert found["g:1"].measure_label == "Escumadeira" and found["g:1"].diff_kcal == Decimal("-8")
    # 192 kcal of potato: 369 g → 370 g (5 g steps) = 192.4 kcal
    assert found["g:2"].grams == Decimal("370") and found["g:2"].measure_key == ""
    # 192 kcal of farofa: 48 g = 3.2 colheres → 3 × 15 = 45 g = 180 kcal (−6.25 %, kept)
    assert found["g:3"].quantity == Decimal("3.0")
    assert "g:4" not in found
    assert list(found) == ["g:2", "g:1", "g:3"]  # closest first


def test_substitutes_outside_the_range_only_by_energy():
    candidates = (Candidate("g:5", "Coco", "fruits", Decimal("400"), (("m5", "Pedaço", Decimal("100")),)),)
    # 50 kcal: 12.5 g = 0.125 pedaço → at least half a pedaço = 200 kcal: out of ±10 %
    assert suggest(target_kcal=Decimal("50"), candidates=candidates) == ()
    (only,) = suggest(target_kcal=Decimal("50"), candidates=candidates, tolerance=None)
    assert only.diff_kcal == Decimal("150")
    assert suggest(target_kcal=Decimal("0"), candidates=candidates) == ()
    assert suggest(target_kcal=Decimal("50"), candidates=candidates, exclude_ref="g:5", tolerance=None) == ()
