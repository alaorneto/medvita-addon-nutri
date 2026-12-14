"""Loading the composition tables, the household measures and the substitution groups."""

from __future__ import annotations

from decimal import Decimal
from io import StringIO
from pathlib import Path

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from ..catalog import CatalogError, read_food_table, read_groups, read_measures

DATA = Path(__file__).resolve().parent / "data"
HEADER = "source_code;name;group_code;edible_fraction;energy_kcal;protein_g"


def run(*args: str) -> str:
    out = StringIO()
    call_command(*args, stdout=out)
    return out.getvalue()


# ------------------------------------------------------------------ parsers (no database)


def test_the_samples_parse():
    taco = read_food_table((DATA / "taco_sample.csv").read_text(encoding="utf-8").splitlines())
    assert len(taco) == 20
    rice = taco[0]
    assert rice.source_code == "1" and dict(rice.nutrients)["protein_g"] == "2.6"
    assert "lipid_g" not in dict(taco[4].nutrients)  # empty cell = unknown, never zero
    assert taco[9].edible_fraction == Decimal("0.65")


@pytest.mark.parametrize(
    ("lines", "line", "message"),
    [
        ([], 1, "empty"),
        (["name;source_code"], 1, "header"),
        ([HEADER + ";vitamin_x", "1;A;;;1;1;1"], 1, "unknown column vitamin_x"),
        ([HEADER + ";protein_g", "1;A;;;1;1;1"], 1, "repeated column"),
        ([HEADER], 2, "no rows"),
        ([HEADER, "1;A;;;100;1", "1;B;;;100;1"], 3, "repeated source_code"),
        ([HEADER, "1;A;;;100;-1"], 2, "protein_g: negative"),
        ([HEADER, "1;A;;;abc;1"], 2, "energy_kcal: not_a_number"),
        ([HEADER, "1;A;;;100"], 2, "expected 6 columns"),
        ([HEADER, "1;;;;100;1"], 2, "name"),
        ([HEADER, "1;A;;1,5;100;1"], 2, "edible_fraction"),
        ([HEADER, "1;A;bad group;;100;1"], 2, "group_code"),
    ],
)
def test_an_invalid_food_file_names_the_line(lines, line, message):
    with pytest.raises(CatalogError) as error:
        read_food_table(lines)
    assert error.value.line == line and message in str(error.value)


def test_measure_and_group_files():
    assert read_measures(["source_code;label;grams", "1;Colher;15,5"])[0].grams == Decimal("15.5")
    with pytest.raises(CatalogError, match="repeated measure"):
        read_measures(["source_code;label;grams", "1;Colher;15", "1;Colher;16"])
    with pytest.raises(CatalogError, match="grams must be positive"):
        read_measures(["source_code;label;grams", "1;Colher;0"])
    groups = read_groups((DATA.parents[1] / "refdata" / "food_groups_v1.csv").read_text(encoding="utf-8").splitlines())
    assert [row.code for row in groups][:3] == ["cereals", "vegetables", "fruits"]


# ------------------------------------------------------------------ commands


@pytest.fixture
def foods_db(skeleton_db):
    from skeleton.testing.applications import open_app

    for label in ("med_patients", "med_scheduling", "med_records", "med_finance", "med_foods"):
        open_app(label)


def test_load_validates_without_confirm_and_then_writes(foods_db):
    from ..models import Food, FoodSource

    path = str(DATA / "taco_sample.csv")
    assert "nothing was written" in run("load_food_table", "taco", path, "--version", "taco-4ed")
    assert not FoodSource.objects.exists()
    assert "20 foods" in run("load_food_table", "taco", path, "--version", "taco-4ed", "--confirm")
    source = FoodSource.objects.get()
    assert source.is_current and source.code == "taco" and "NEPA" in source.citation
    assert Food.objects.filter(source=source).count() == 20
    rice = Food.objects.get(source=source, source_code="3")
    assert rice.search_text == "arroz, tipo 1, cozido" and rice.nutrients["energy_kcal"] == "128"
    assert "already loaded; nothing changed" in run(
        "load_food_table", "taco", path, "--version", "taco-4ed", "--confirm"
    )
    assert Food.objects.count() == 20


def test_a_new_version_keeps_the_old_rows_and_becomes_current(foods_db, tmp_path):
    from ..models import Food, FoodSource

    path = DATA / "taco_sample.csv"
    run("load_food_table", "taco", str(path), "--version", "taco-4ed", "--confirm")
    changed = tmp_path / "taco.csv"
    changed.write_text(
        path.read_text(encoding="utf-8").replace(
            "Arroz, tipo 1, cozido;cereals;;128", "Arroz, tipo 1, cozido;cereals;;129"
        ),
        encoding="utf-8",
    )
    with pytest.raises(CommandError, match="another content"):
        run("load_food_table", "taco", str(changed), "--version", "taco-4ed", "--confirm")
    run("load_food_table", "taco", str(changed), "--version", "taco-4ed-r2", "--confirm")
    old, new = FoodSource.objects.order_by("loaded_at")
    assert (old.version, old.is_current, new.version, new.is_current) == ("taco-4ed", False, "taco-4ed-r2", True)
    assert Food.objects.get(source=old, source_code="3").nutrients["energy_kcal"] == "128"
    assert Food.objects.get(source=new, source_code="3").nutrients["energy_kcal"] == "129"
    run("load_food_table", "pof", str(DATA / "pof_sample.csv"), "--version", "pof-2017", "--confirm")
    assert FoodSource.objects.filter(is_current=True).count() == 2


def test_an_invalid_file_writes_nothing(foods_db, tmp_path):
    from ..models import Food, FoodSource

    broken = tmp_path / "broken.csv"
    lines = (DATA / "taco_sample.csv").read_text(encoding="utf-8").splitlines()
    lines[16] = lines[16].replace(";159;", ";-159;")
    broken.write_text("\n".join(lines), encoding="utf-8")
    with pytest.raises(CommandError, match="line 17: energy_kcal: negative"):
        run("load_food_table", "taco", str(broken), "--version", "taco-4ed", "--confirm")
    with pytest.raises(CommandError, match="Use a version"):
        run("load_food_table", "taco", str(DATA / "taco_sample.csv"), "--version", "TACO 4", "--confirm")
    assert not FoodSource.objects.exists() and not Food.objects.exists()


def test_household_measures_need_the_loaded_version(foods_db, tmp_path):
    from ..models import HouseholdMeasure

    measures = str(DATA / "pof_measures_sample.csv")
    with pytest.raises(CommandError, match="not loaded"):
        run("load_household_measures", "pof", measures, "--version", "pof-2017", "--confirm")
    run("load_food_table", "pof", str(DATA / "pof_sample.csv"), "--version", "pof-2017", "--confirm")
    unknown = tmp_path / "unknown.csv"
    unknown.write_text("source_code;label;grams\n999;Colher;10\n", encoding="utf-8")
    with pytest.raises(CommandError, match="line 2: unknown source_code 999"):
        run("load_household_measures", "pof", str(unknown), "--version", "pof-2017", "--confirm")
    assert "nothing was written" in run("load_household_measures", "pof", measures, "--version", "pof-2017")
    run("load_household_measures", "pof", measures, "--version", "pof-2017", "--confirm")
    assert HouseholdMeasure.objects.count() == 5
    assert "nothing changed" in run("load_household_measures", "pof", measures, "--version", "pof-2017", "--confirm")


def test_groups_from_the_package_file(foods_db, tmp_path):
    from ..models import FoodGroup

    run("load_food_groups", "--version", "v1", "--confirm")
    assert FoodGroup.objects.filter(is_current=True).count() == 8
    assert "nothing changed" in run("load_food_groups", "--version", "v1", "--confirm")
    other = tmp_path / "groups.csv"
    other.write_text("code;name;exchange_basis_kcal\ncereals;Cereais;160\n", encoding="utf-8")
    with pytest.raises(CommandError, match="another content"):
        run("load_food_groups", str(other), "--version", "v1", "--confirm")
    run("load_food_groups", str(other), "--version", "v2", "--confirm")
    assert list(FoodGroup.objects.filter(is_current=True).values_list("code", "catalog_version")) == [("cereals", "v2")]
    assert FoodGroup.objects.filter(catalog_version="v1").count() == 8
