"""The clinic's food library: setup, its own foods and measures, isolation and the global tables."""

from __future__ import annotations

from decimal import Decimal

import pytest

from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound, Unavailable
from skeleton.testing.service_api import assert_service_contract

from ..service_api import CustomFoodInput, FoodService
from .helpers import food_input, setup_library


def service():
    return FoodService()


def test_service_contract():
    assert_service_contract(FoodService)


def test_setup_is_idempotent_and_only_for_the_administrator(clinic):
    library = setup_library(clinic)
    assert library.is_default and library.writable
    assert setup_library(clinic).sysid == library.sysid
    with clinic.as_user(clinic.a.admin) as admin:
        with pytest.raises(Conflict) as error:
            service().setup(actor=admin, idempotency_key="other")
        assert error.value.code == "already_set_up"
        with pytest.raises(InvalidInput):
            service().setup(actor=admin, member_group_ids=["bad"], idempotency_key="x")
    for person in (clinic.a.reception, clinic.a.nutritionist):
        with clinic.as_user(person) as actor, pytest.raises(Forbidden):
            service().setup(actor=actor, idempotency_key="library")


def test_who_reads_the_library(clinic, subtests):
    library = setup_library(clinic)
    for role in ("nutritionist", "nutrologist", "doctor", "solo"):
        with subtests.test(role=role), clinic.as_user(getattr(clinic.a, role)) as actor:
            info = service().library(actor=actor)
            assert info.sysid == library.sysid and info.writable
    for role in ("reception", "finance"):
        with subtests.test(role=role), clinic.as_user(getattr(clinic.a, role)) as actor:
            with pytest.raises(NotFound):
                service().library(actor=actor)
            with pytest.raises(NotFound):
                service().search(actor=actor, query="arroz")
            with pytest.raises(NotFound):
                service().custom_foods(actor=actor)
    with subtests.test(role="other organization"), clinic.as_user(clinic.b.nutritionist, clinic.org_b) as actor:
        with pytest.raises(NotFound):
            service().library(actor=actor)


def test_own_food_lifecycle_with_cas_and_idempotency(clinic):
    setup_library(clinic)
    with clinic.as_user(clinic.a.nutritionist) as actor:
        food = service().create_custom_food(actor=actor, data=food_input(), idempotency_key="pao")
        assert food.ref == f"c:{food.sysid}"
        assert dict(food.nutrients) == {"energy_kcal": Decimal(250), "protein_g": Decimal("9.4")}
        assert service().create_custom_food(actor=actor, data=food_input(), idempotency_key="pao").sysid == food.sysid
        changed = service().update_custom_food(
            actor=actor, food_id=food.sysid, data=food_input("Pão integral"), expected_revision=food.revision
        )
        assert changed.name == "Pão integral" and changed.revision == food.revision + 1
        with pytest.raises(Conflict) as error:
            service().update_custom_food(
                actor=actor, food_id=food.sysid, data=food_input("Outro"), expected_revision=food.revision
            )
        assert error.value.code == "stale_revision"
        inactive = service().set_custom_food_active(
            actor=actor, food_id=food.sysid, active=False, expected_revision=changed.revision
        )
        assert not inactive.is_active
        assert service().custom_foods(actor=actor) == ()
        assert [item.sysid for item in service().custom_foods(actor=actor, include_inactive=True)] == [food.sysid]


def test_two_updates_with_the_same_revision_have_one_winner(clinic):
    setup_library(clinic)
    with clinic.as_user(clinic.a.nutritionist) as actor:
        food = service().create_custom_food(actor=actor, data=food_input())
        service().update_custom_food(actor=actor, food_id=food.sysid, data=food_input("A"), expected_revision=1)
        with pytest.raises(Conflict):
            service().update_custom_food(actor=actor, food_id=food.sysid, data=food_input("B"), expected_revision=1)
        assert service().custom_food(actor=actor, food_id=food.sysid).name == "A"


@pytest.mark.parametrize(
    ("values", "field"),
    [
        ({"name": "  "}, "name"),
        ({"nutrients": (("protein_g", Decimal(1)),)}, "nutrients.energy_kcal"),
        ({"nutrients": (("energy_kcal", Decimal(-1)),)}, "nutrients.energy_kcal"),
        ({"nutrients": (("energy_kcal", Decimal(100)), ("vitamin_x", Decimal(1)))}, "nutrients.vitamin_x"),
        ({"label_source": "label"}, "serving_grams"),
        ({"label_source": "recipe"}, "label_source"),
        ({"serving_grams": Decimal(0)}, "serving_grams"),
        ({"group_code": "nao_existe"}, "group_code"),
    ],
)
def test_invalid_own_food_names_the_field(clinic, values, field):
    setup_library(clinic)
    data = {"name": "Biscoito", "nutrients": (("energy_kcal", Decimal(450)),), **values}
    with clinic.as_user(clinic.a.nutritionist) as actor, pytest.raises(InvalidInput) as error:
        service().create_custom_food(actor=actor, data=CustomFoodInput(**data))
    assert field in error.value.errors


def test_reception_and_organization_b_never_see_the_food(clinic):
    setup_library(clinic)
    setup_library(clinic, clinic.b)
    with clinic.as_user(clinic.a.nutritionist) as actor:
        food = service().create_custom_food(actor=actor, data=food_input())
    with clinic.as_user(clinic.b.nutritionist, clinic.org_b) as actor:
        with pytest.raises(NotFound):
            service().custom_food(actor=actor, food_id=food.sysid)
        with pytest.raises(NotFound):
            service().food_vectors(actor=actor, refs=(food.ref,))
        with pytest.raises(NotFound):
            service().update_custom_food(actor=actor, food_id=food.sysid, data=food_input(), expected_revision=1)
        assert service().custom_foods(actor=actor) == ()
    with clinic.as_user(clinic.a.reception) as actor, pytest.raises(NotFound):
        service().custom_food(actor=actor, food_id=food.sysid)


def test_with_the_app_disabled_everything_is_unavailable(clinic):
    setup_library(clinic)
    with clinic.as_user(clinic.a.nutritionist) as actor:
        food = service().create_custom_food(actor=actor, data=food_input())
    with clinic.app_disabled("med_foods"), clinic.as_user(clinic.a.nutritionist) as actor:
        with pytest.raises(Unavailable):
            service().library(actor=actor)
        with pytest.raises(Unavailable):
            service().custom_food(actor=actor, food_id=food.sysid)


def test_measures_of_the_clinic(clinic):
    setup_library(clinic)
    with clinic.as_user(clinic.a.nutritionist) as actor:
        food = service().create_custom_food(
            actor=actor,
            data=food_input(
                label_source="label",
                serving_grams=Decimal(30),
                serving_label="3 biscoitos",
            ),
        )
        measure = service().add_custom_measure(actor=actor, ref=food.ref, label="1 pacote", grams=Decimal(120))
        with pytest.raises(Conflict):
            service().add_custom_measure(actor=actor, ref=food.ref, label="1 pacote", grams=Decimal(100))
        labels = [
            (item.label, item.grams, item.sysid is None) for item in service().measures(actor=actor, ref=food.ref)
        ]
        assert labels == [("3 biscoitos", Decimal(30), True), ("1 pacote", Decimal(120), False)]
        service().remove_custom_measure(actor=actor, measure_id=measure.sysid, expected_revision=measure.revision)
        assert [item.label for item in service().measures(actor=actor, ref=food.ref)] == ["3 biscoitos"]
        with pytest.raises(InvalidInput):
            service().add_custom_measure(actor=actor, ref="x:1", label="a", grams=Decimal(1))
        with pytest.raises(InvalidInput):
            service().add_custom_measure(actor=actor, ref=food.ref, label="a", grams=Decimal("0.0001"))


def test_global_tables_refuse_writes_outside_the_load_command(clinic):
    from django.db import DatabaseError, connection, transaction
    from django.utils import timezone

    from ..models import FoodSource

    row = FoodSource(code="taco", version="x", name="TACO", citation="c", loaded_at=timezone.now())
    with clinic.as_user(clinic.a.admin):
        # The model refuses with the core's SystemContextRequired (not a public surface to import).
        with pytest.raises(Exception) as refused:
            row.save()
        assert type(refused.value).__name__ == "SystemContextRequired"
        with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO med_foods_foodsource (sysid, revision, created_at, updated_at, code, version, name,"
                " citation, license_note, loaded_at, is_current) VALUES (gen_random_uuid(), 1, now(), now(),"
                " 'taco', 'sql', 'TACO', 'c', '', now(), false)"
            )
    assert not FoodSource.objects.filter(version__in=("x", "sql")).exists()


def test_library_tables_follow_the_derived_contract(skeleton_db, subtests):
    from skeleton.testing.applications import open_app
    from skeleton.testing.derived import assert_derived_access_contract
    from skeleton.testing.service_api import build_service_scenario

    from ..models import CustomFood, CustomMeasure, FoodLibrary, Recipe, RecipeItem

    # The suites whole, as the platform offers them: med_foods is only switched on with med_nutrition (#116).
    for label in ("med_patients", "med_scheduling", "med_records", "med_finance", "med_foods", "med_nutrition"):
        open_app(label)

    def make_library(*, organization, owner):
        row = FoodLibrary(organization=organization, owner=owner, visibility="private", name="Biblioteca")
        row.save()
        return row

    def make_food(library):
        row = CustomFood(
            organization_id=library.organization_id,
            library=library,
            name="Pão",
            nutrients={"energy_kcal": "250"},
            search_text="pao",
        )
        row.save()
        return row

    def make_measure(library):
        row = CustomMeasure(
            organization_id=library.organization_id, library=library, food_ref=f"g:{library.pk}", label="x", grams=1
        )
        row.save()
        return row

    def make_recipe(library):
        row = Recipe(organization_id=library.organization_id, library=library, name="Sopa", search_text="sopa")
        row.save()
        return row

    def make_recipe_item(library):
        # Two hops: the ingredient derives from the recipe, which derives from the library.
        row = RecipeItem(
            organization_id=library.organization_id,
            recipe=make_recipe(library),
            food_ref=f"g:{library.pk}",
            food_name="Arroz",
            grams=1,
        )
        row.save()
        return row

    for model, maker in (
        (CustomFood, make_food),
        (CustomMeasure, make_measure),
        (Recipe, make_recipe),
        (RecipeItem, make_recipe_item),
    ):
        with subtests.test(table=model.__name__):
            scenario = build_service_scenario(model, slug=f"derived-{model.__name__.lower()}")
            assert_derived_access_contract(
                child_model=model, make_anchor=make_library, make_child=maker, scenario=scenario
            )
