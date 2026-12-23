"""Recipes of the clinic (RF-21, #91): totals per serving and per 100 g, the photograph of the ingredients,
the recipe as a food (``r:``) and the isolation between organizations."""

from __future__ import annotations

from decimal import Decimal

import pytest
from django.test import Client
from django.urls import reverse

from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound
from skeleton.testing.service_api import assert_service_contract

from ..compute import ComputeError, ItemInput, parse_ref, recipe_totals
from ..service_api import CustomFoodInput, FoodService, RecipeInput
from .helpers import setup_library

RICE = (("energy_kcal", Decimal("360")), ("protein_g", Decimal("7.2")), ("carbohydrate_g", Decimal("78.8")))
BEANS = (("energy_kcal", Decimal("324")), ("protein_g", Decimal("20")), ("fiber_g", Decimal("18.4")))


def service():
    return FoodService()


def test_service_contract():
    assert_service_contract(FoodService)


def test_rf21_recipe_totals_per_serving_and_per_100g():
    items = (ItemInput(Decimal(200), dict(RICE)), ItemInput(Decimal(100), dict(BEANS)))
    totals = recipe_totals(items, servings=4, yield_grams=Decimal(900))  # cooked: water absorbed
    assert totals.total.get("energy_kcal") == Decimal(720) + Decimal(324)
    assert dict(totals.per_serving)["energy_kcal"] == Decimal(261)
    assert dict(totals.per_100g)["energy_kcal"] == Decimal(1044) * 100 / 900
    assert totals.serving_grams == Decimal(225) and totals.grams == Decimal(300)
    # Fiber is only in the beans and carbohydrate only in the rice: partial sums, out of the vector.
    assert totals.incomplete == {"fiber_g", "carbohydrate_g"} | (totals.incomplete - {"fiber_g", "carbohydrate_g"})
    assert {"fiber_g", "carbohydrate_g"} <= totals.incomplete
    assert {code for code, _ in totals.vector} == {"energy_kcal", "protein_g"}
    without_yield = recipe_totals(items, servings=1)
    assert without_yield.yield_grams == Decimal(300)
    for kwargs in ({"servings": 0}, {"servings": 2, "yield_grams": Decimal(0)}):
        with pytest.raises(ComputeError):
            recipe_totals(items, **kwargs)
    with pytest.raises(ComputeError):
        recipe_totals((), servings=1)
    assert parse_ref("r:" + "0" * 8 + "-0000-0000-0000-" + "0" * 12).is_recipe


@pytest.fixture
def kitchen(clinic):
    setup_library(clinic)
    setup_library(clinic, clinic.b)
    with clinic.as_user(clinic.a.nutritionist) as actor:
        rice = service().create_custom_food(actor=actor, data=CustomFoodInput(name="Arroz cru da casa", nutrients=RICE))
        beans = service().create_custom_food(
            actor=actor, data=CustomFoodInput(name="Feijão cru da casa", nutrients=BEANS)
        )
    return clinic, rice, beans


def _recipe_with_items(actor, rice, beans):
    recipe = service().create_recipe(
        actor=actor,
        data=RecipeInput(name="Arroz com feijão", servings=4, yield_grams=Decimal(900)),
        idempotency_key="r",
    )
    assert recipe.totals is None and recipe.nutrients == () and recipe.ref.startswith("r:")
    recipe = service().add_recipe_item(
        actor=actor, recipe_id=recipe.sysid, ref=rice.ref, grams=Decimal(200), expected_revision=recipe.revision
    )
    return service().add_recipe_item(
        actor=actor, recipe_id=recipe.sysid, ref=beans.ref, grams=Decimal(100), expected_revision=recipe.revision
    )


def test_rf21_a_recipe_is_a_food_with_its_serving(kitchen):
    clinic, rice, beans = kitchen
    with clinic.as_user(clinic.a.nutritionist) as actor:
        recipe = _recipe_with_items(actor, rice, beans)
        assert [item.name for item in recipe.items] == ["Arroz cru da casa", "Feijão cru da casa"]
        assert recipe.serving_grams == Decimal(225)
        assert dict(recipe.nutrients)["energy_kcal"] == Decimal(1044) * 100 / 900
        (vector,) = service().food_vectors(actor=actor, refs=(recipe.ref,))
        assert vector.source_code == "custom" and vector.source_version == f"recipe-r{recipe.revision}"
        assert [(m.label, m.grams) for m in vector.measures] == [("Porção da receita", Decimal(225))]
        hits = service().search(actor=actor, query="arroz com")
        assert hits[0].ref == recipe.ref and hits[0].own
        # A recipe is not an ingredient of another.
        with pytest.raises(InvalidInput) as nested:
            service().add_recipe_item(
                actor=actor,
                recipe_id=recipe.sysid,
                ref=recipe.ref,
                grams=Decimal(10),
                expected_revision=recipe.revision,
            )
        assert "ref" in nested.value.errors
        with pytest.raises(Conflict):
            service().add_recipe_item(
                actor=actor, recipe_id=recipe.sysid, ref=rice.ref, grams=Decimal(10), expected_revision=1
            )
        # The ingredient keeps the photograph after the food changes (RN-06).
        service().update_custom_food(
            actor=actor,
            food_id=rice.sysid,
            data=CustomFoodInput(name="Arroz cru da casa", nutrients=(("energy_kcal", Decimal(1)),)),
            expected_revision=rice.revision,
        )
        again = service().recipe(actor=actor, recipe_id=recipe.sysid)
        assert dict(again.items[0].nutrients)["energy_kcal"] == Decimal(360)
        # Removing an ingredient recalculates; changing the yield too.
        smaller = service().remove_recipe_item(
            actor=actor, recipe_id=recipe.sysid, item_id=again.items[1].sysid, expected_revision=again.revision
        )
        assert len(smaller.items) == 1 and dict(smaller.nutrients)["energy_kcal"] == Decimal(720) * 100 / 900
        changed = service().update_recipe(
            actor=actor,
            recipe_id=recipe.sysid,
            data=RecipeInput(name="Arroz cozido", servings=2),
            expected_revision=smaller.revision,
        )
        assert changed.serving_grams == Decimal(100) and dict(changed.nutrients)["energy_kcal"] == Decimal(360)
        with pytest.raises(InvalidInput) as heavy:
            service().update_recipe(
                actor=actor,
                recipe_id=recipe.sysid,
                data=RecipeInput(name="Arroz", servings=1, yield_grams=Decimal(1)),
                expected_revision=changed.revision,
            )
        assert "yield_grams" in heavy.value.errors
        off = service().set_recipe_active(
            actor=actor, recipe_id=recipe.sysid, active=False, expected_revision=changed.revision
        )
        assert not off.is_active and not [
            hit for hit in service().search(actor=actor, query="arroz") if hit.ref == recipe.ref
        ]
        assert service().food_vectors(actor=actor, refs=(recipe.ref,))  # an old plan item still resolves


def test_the_quantities_change_together_with_one_revision(kitchen):
    clinic, rice, beans = kitchen
    with clinic.as_user(clinic.a.nutritionist) as actor:
        recipe = _recipe_with_items(actor, rice, beans)
        first, second = (item.sysid for item in recipe.items)
        changed = service().set_recipe_quantities(
            actor=actor,
            recipe_id=recipe.sysid,
            grams=((first, Decimal(100)), (second, Decimal(50))),
            expected_revision=recipe.revision,
        )
        assert [item.grams for item in changed.items] == [Decimal(100), Decimal(50)]
        assert changed.revision == recipe.revision + 1
        assert dict(changed.nutrients)["energy_kcal"] == Decimal(522) * 100 / 900
        same = service().set_recipe_quantities(
            actor=actor, recipe_id=recipe.sysid, grams=((first, Decimal(100)),), expected_revision=changed.revision
        )
        assert same.revision == changed.revision
        with pytest.raises(Conflict):
            service().set_recipe_quantities(
                actor=actor, recipe_id=recipe.sysid, grams=((first, Decimal(1)),), expected_revision=recipe.revision
            )
        with pytest.raises(InvalidInput):
            service().set_recipe_quantities(
                actor=actor, recipe_id=recipe.sysid, grams=((first, Decimal(0)),), expected_revision=changed.revision
            )
        other = service().create_recipe(actor=actor, data=RecipeInput("Sopa"))
        with pytest.raises(NotFound):
            service().set_recipe_quantities(
                actor=actor, recipe_id=other.sysid, grams=((first, Decimal(1)),), expected_revision=other.revision
            )
    for user, organization in ((clinic.b.nutritionist, clinic.org_b), (clinic.a.reception, clinic.a.organization)):
        with clinic.as_user(user, organization) as actor, pytest.raises(NotFound):
            service().set_recipe_quantities(
                actor=actor, recipe_id=recipe.sysid, grams=((first, Decimal(1)),), expected_revision=changed.revision
            )


@pytest.mark.parametrize(
    ("values", "field"),
    [
        ({"name": ""}, "name"),
        ({"servings": 0}, "servings"),
        ({"yield_grams": Decimal(-1)}, "yield_grams"),
        ({"group_code": "nope"}, "group_code"),
    ],
)
def test_an_invalid_recipe_names_the_field(kitchen, values, field):
    clinic, _rice, _beans = kitchen
    data = {"name": "Sopa", **values}
    with clinic.as_user(clinic.a.nutritionist) as actor, pytest.raises(InvalidInput) as refused:
        service().create_recipe(actor=actor, data=RecipeInput(**data))
    assert field in refused.value.errors


def test_reception_and_organization_b_never_see_the_recipe(kitchen):
    clinic, rice, beans = kitchen
    with clinic.as_user(clinic.a.nutritionist) as actor:
        recipe = _recipe_with_items(actor, rice, beans)
    with clinic.as_user(clinic.b.nutritionist, clinic.org_b) as actor:
        for call in (
            lambda: service().recipe(actor=actor, recipe_id=recipe.sysid),
            lambda: service().food_vectors(actor=actor, refs=(recipe.ref,)),
            lambda: service().update_recipe(
                actor=actor, recipe_id=recipe.sysid, data=RecipeInput("X"), expected_revision=1
            ),
            lambda: service().remove_recipe_item(
                actor=actor, recipe_id=recipe.sysid, item_id=recipe.items[0].sysid, expected_revision=recipe.revision
            ),
        ):
            with pytest.raises(NotFound):
                call()
        assert service().recipes(actor=actor) == ()
        # Organization B cannot use A's food as an ingredient either.
        mine = service().create_recipe(actor=actor, data=RecipeInput("Sopa"))
        with pytest.raises(NotFound):
            service().add_recipe_item(
                actor=actor, recipe_id=mine.sysid, ref=rice.ref, grams=Decimal(10), expected_revision=mine.revision
            )
    with clinic.as_user(clinic.a.reception) as actor:
        with pytest.raises(NotFound):
            service().recipe(actor=actor, recipe_id=recipe.sysid)
        with pytest.raises((NotFound, Forbidden)):
            service().create_recipe(actor=actor, data=RecipeInput("Sopa"))


def test_the_pages_create_a_recipe_and_add_an_ingredient(kitchen):
    clinic, rice, _beans = kitchen
    client = Client()
    client.force_login(clinic.a.nutritionist)
    organization = clinic.a.pk
    created = client.post(
        reverse("med_foods:recipe_new", args=(organization,)),
        {"name": "Arroz da vó", "servings": "2", "yield_grams": "", "group_code": "", "instructions": "Cozinhe."},
    )
    assert created.status_code == 302
    address = created["Location"]
    found = client.post(address, {"action": "search", "q": "arroz cru"})
    assert found.status_code == 200 and [row["hit"].ref for row in found.context["hits"]] == [rice.ref]
    revision = found.context["recipe"].revision
    # Without the amount nothing is added: the page keeps the search and says what is missing.
    unweighed = client.post(address, {"q": "arroz cru", "add": rice.ref, "grams": "", "revision": revision})
    assert unweighed.status_code == 400 and "Informe a quantidade" in unweighed.content.decode()
    assert unweighed.context["hits"] and not unweighed.context["recipe"].items
    added = client.post(address, {"q": "arroz cru", "add": rice.ref, "grams": "150", "revision": revision}, follow=True)
    recipe = added.context["recipe"]
    assert [item.name for item in recipe.items] == ["Arroz cru da casa"] and recipe.serving_grams == Decimal(75)
    assert "Cozinhe." in added.content.decode()
    quantities = reverse("med_foods:recipe_quantities", args=(organization, recipe.sysid))
    field = f"grams-{recipe.items[0].sysid}"
    changed = client.post(quantities, {field: "300", "revision": recipe.revision}, follow=True).context["recipe"]
    assert changed.serving_grams == Decimal(150)
    for data in ({field: "0", "revision": changed.revision}, {field: "10", "revision": recipe.revision}):
        kept = client.post(quantities, data, follow=True).context["recipe"]
        assert kept.items[0].grams == Decimal(300)
    listing = client.get(reverse("med_foods:recipes", args=(organization,)))
    assert listing.status_code == 200 and "Arroz da vó" in listing.content.decode()
    client.force_login(clinic.a.reception)
    assert client.get(address).status_code == 404
