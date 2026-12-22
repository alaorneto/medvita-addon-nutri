"""Searching foods and reading their vectors for a snapshot."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest
from django.core.management import call_command

from skeleton.service_api import InvalidInput, NotFound

from ..service_api import FoodService
from .helpers import food_input, setup_library

DATA = Path(__file__).resolve().parent / "data"


@pytest.fixture
def stocked(clinic):
    for args in (
        ("load_food_groups", "--version", "v1", "--confirm"),
        ("load_food_table", "taco", str(DATA / "taco_sample.csv"), "--version", "taco-4ed", "--confirm"),
        ("load_food_table", "pof", str(DATA / "pof_sample.csv"), "--version", "pof-2017", "--confirm"),
        ("load_household_measures", "pof", str(DATA / "pof_measures_sample.csv"), "--version", "pof-2017", "--confirm"),
    ):
        call_command(*args, verbosity=0)
    setup_library(clinic)
    setup_library(clinic, clinic.b)
    return clinic


def service():
    return FoodService()


def test_search_without_accents_by_prefix_first(stocked, subtests):
    with stocked.as_user(stocked.a.nutritionist) as actor:
        mine = service().create_custom_food(
            actor=actor, data=food_input("Feijão tropeiro da casa", group_code="legumes")
        )
        with subtests.test("accents"):
            names = [hit.name for hit in service().search(actor=actor, query="feijao")]
            # The clinic's own first among the names that start with the words, then by name.
            assert names == ["Feijão tropeiro da casa", "Feijão preto cozido", "Feijão, carioca, cozido"]
        with subtests.test("prefix first"):
            hits = service().search(actor=actor, query="arroz")
            assert all(hit.name.lower().startswith("arroz") for hit in hits)
            assert {hit.source_code for hit in hits} == {"taco", "pof"}
        with subtests.test("words anywhere"):
            names = [hit.name for hit in service().search(actor=actor, query="cozido frango")]
            assert names == []
            names = [hit.name for hit in service().search(actor=actor, query="cozido arroz")]
            assert set(names) == {"Arroz, integral, cozido", "Arroz, tipo 1, cozido", "Arroz polido cozido"}
        with subtests.test("own food"):
            hit = next(hit for hit in service().search(actor=actor, query="tropeiro"))
            assert hit.own and hit.ref == mine.ref and hit.energy_kcal == Decimal(250)
            assert service().search(actor=actor, query="tropeiro", include_own=False) == ()
        with subtests.test("a typo comes after the exact names"):
            assert "Feijão preto cozido" in [hit.name for hit in service().search(actor=actor, query="feijoa preto")]
        with subtests.test("filters"):
            hits = service().search(actor=actor, query="", sources=("pof",), group="fruits", include_own=False)
            assert {hit.name for hit in hits} == {"Mamão papaia", "Manga", "Abacaxi"}
            assert len(service().search(actor=actor, query="", limit=5)) == 5
        with subtests.test("invalid"):
            for kwargs in (
                {"query": "x" * 101},
                {"query": "a"},
                {"query": "arroz", "sources": ("tbca2",)},
                {"query": "arroz", "limit": 51},
            ):
                with pytest.raises(InvalidInput):
                    service().search(actor=actor, **kwargs)
    with stocked.as_user(stocked.b.nutritionist, stocked.org_b) as actor:
        assert service().search(actor=actor, query="tropeiro") == ()


def test_vectors_photograph_name_version_nutrients_and_measures(stocked):
    with stocked.as_user(stocked.a.nutritionist) as actor:
        rice = next(hit for hit in service().search(actor=actor, query="arroz polido"))
        banana = next(hit for hit in service().search(actor=actor, query="banana"))
        own = service().create_custom_food(
            actor=actor, data=food_input("Barra da casa", label_source="label", serving_grams=Decimal(25))
        )
        vectors = service().food_vectors(actor=actor, refs=(rice.ref, own.ref, rice.ref, banana.ref))
        assert [vector.ref for vector in vectors] == [rice.ref, own.ref, banana.ref]
        first = vectors[0]
        assert (first.source_code, first.source_version) == ("pof", "pof-2017")
        assert first.nutrient_map()["energy_kcal"] == Decimal(128)
        assert [(m.label, m.grams) for m in first.measures] == [
            ("Colher de sopa cheia", Decimal("25.000")),
            ("Escumadeira média cheia", Decimal("90.000")),
        ]
        assert vectors[1].source_version == f"custom-r{own.revision}" and vectors[1].measures[0].grams == Decimal(25)
        assert vectors[2].edible_fraction == Decimal("0.6500")
        assert vectors[2].nutrient_map()["lipid_g"] == Decimal("0.1")
        assert "sodium_mg" not in vectors[2].nutrient_map()  # empty in the table: unknown, never zero
    with stocked.as_user(stocked.b.nutritionist, stocked.org_b) as actor:
        with pytest.raises(NotFound):
            service().food_vectors(actor=actor, refs=(rice.ref, own.ref))
        assert service().food_vectors(actor=actor, refs=(rice.ref,))[0].name == "Arroz polido cozido"


def test_vectors_cost_the_same_queries_for_one_or_forty_refs(stocked):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    with stocked.as_user(stocked.a.nutritionist) as actor:
        refs = tuple(hit.ref for hit in service().search(actor=actor, query="", limit=40, include_own=False))
        own = tuple(service().create_custom_food(actor=actor, data=food_input(f"Própria {n}")).ref for n in range(10))
        assert len(refs) == 40
        with CaptureQueriesContext(connection) as one:
            service().food_vectors(actor=actor, refs=refs[:1] + own[:1])
        with CaptureQueriesContext(connection) as many:
            service().food_vectors(actor=actor, refs=refs + own)
        assert len(many.captured_queries) == len(one.captured_queries)


@pytest.mark.parametrize("ref", ["c:1", "food", "g:00000000-0000-0000-0000-00000000000z"])
def test_malformed_reference(stocked, ref):
    with stocked.as_user(stocked.a.nutritionist) as actor, pytest.raises(InvalidInput):
        service().food_vectors(actor=actor, refs=(ref,))


def test_unknown_reference_is_not_found(stocked):
    with stocked.as_user(stocked.a.nutritionist) as actor, pytest.raises(NotFound):
        service().food_vectors(actor=actor, refs=("g:00000000-0000-0000-0000-000000000000",))
