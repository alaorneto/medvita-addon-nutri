"""The official tables shipped in ``refdata/`` (#90): the SHA-256 check and the load by ``--packaged``."""

from __future__ import annotations

import hashlib
import shutil
from decimal import Decimal

import pytest
from django.core.management.base import CommandError

from .. import packaged
from ..catalog import read_food_table, read_measures
from .test_load_commands import foods_db as foods_db  # the fixture
from .test_load_commands import run


def test_every_packaged_file_matches_its_sha256():
    digests = packaged.expected_digests()
    files = {name for name, _version in (*packaged.TABLES.values(), *packaged.MEASURES.values())}
    assert set(digests) == files
    for name in files:
        assert hashlib.sha256((packaged.REFDATA / name).read_bytes()).hexdigest() == digests[name]


def test_the_packaged_tables_parse():
    taco = read_food_table(packaged.checked("taco_4ed.csv").read_text(encoding="utf-8").splitlines())
    assert len(taco) == 596 and "591" not in {row.source_code for row in taco}  # all "*" in the sheet
    rice = next(row for row in taco if row.source_code == "1")
    assert rice.name == "Arroz, integral, cozido" and dict(rice.nutrients)["energy_kcal"] == "124"
    assert "cholesterol_mg" not in dict(rice.nutrients)  # NA in the TACO: unknown, never zero
    assert dict(rice.nutrients)["riboflavin_mg"] == "0"  # Tr: a trace
    shoulder = next(row for row in taco if row.source_code == "373")
    assert "pyridoxine_mg" not in dict(shoulder.nutrients)  # ",0,02" in the official sheet: never guessed
    pof = read_food_table(packaged.checked("pof_2008_2009.csv").read_text(encoding="utf-8").splitlines())
    assert len(pof) == 1971
    polished = next(row for row in pof if row.source_code == "6300101-99")
    assert dict(polished.nutrients)["thiamin_mg"] == "0"  # "-" in the POF: a zero (IBGE conventions)
    measures = read_measures(packaged.checked("pof_2008_2009_measures.csv").read_text(encoding="utf-8").splitlines())
    assert len(measures) == 7868 and {row.source_code for row in measures} <= {row.source_code for row in pof}
    assert not {row.label for row in measures} & {"Grama", "Quilo"}


def test_a_changed_file_is_refused(tmp_path):
    for name in ("SHA256SUMS", "taco_4ed.csv"):
        shutil.copy(packaged.REFDATA / name, tmp_path / name)
    assert packaged.checked("taco_4ed.csv", tmp_path)
    with (tmp_path / "taco_4ed.csv").open("a", encoding="utf-8") as handle:
        handle.write("9999;Alimento acrescentado;;;1\n")
    with pytest.raises(packaged.PackagedFileError, match="does not match"):
        packaged.checked("taco_4ed.csv", tmp_path)
    with pytest.raises(packaged.PackagedFileError, match="not a packaged file"):
        packaged.checked("other.csv", tmp_path)


def test_load_the_packaged_tables(foods_db, monkeypatch, tmp_path):
    from ..models import Food, FoodSource, HouseholdMeasure

    with pytest.raises(CommandError, match="neither a file"):
        run("load_food_table", "taco", "x.csv", "--packaged")
    with pytest.raises(CommandError, match="No measures of taco"):
        run("load_household_measures", "taco", "--packaged")
    assert "596 foods are valid" in run("load_food_table", "taco", "--packaged")
    assert "loaded: 596 foods" in run("load_food_table", "taco", "--packaged", "--confirm")
    assert "nothing changed" in run("load_food_table", "taco", "--packaged", "--confirm")
    run("load_food_table", "pof", "--packaged", "--confirm")
    assert "7868 measures of pof pof-2008-2009 loaded" in run(
        "load_household_measures", "pof", "--packaged", "--confirm"
    )
    pof = FoodSource.all_objects.get(code="pof", version="pof-2008-2009")
    assert pof.is_current and "2008-2009" in pof.citation and "2011" in pof.citation
    assert Food.all_objects.filter(source=pof).count() == 1971
    caneca = HouseholdMeasure.all_objects.get(food__source=pof, food__source_code="6300101-99", label="Caneca")
    assert caneca.grams == Decimal(100)
    # A package whose file was changed loads nothing.
    for name in ("SHA256SUMS", "pof_2008_2009.csv", "taco_4ed.csv"):
        shutil.copy(packaged.REFDATA / name, tmp_path / name)
    (tmp_path / "taco_4ed.csv").write_text("source_code;name;group_code;edible_fraction\n", encoding="utf-8")
    monkeypatch.setattr(packaged, "REFDATA", tmp_path)
    monkeypatch.setattr(packaged.checked, "__defaults__", (tmp_path,))
    with pytest.raises(CommandError, match="SHA256SUMS"):
        run("load_food_table", "taco", "--packaged")
