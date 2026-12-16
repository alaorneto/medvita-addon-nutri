"""The shopping list of a final plan (RF-22, #92): days, recipes opened into ingredients, groups, household
measures, the read in the chart's trail and the denials."""

from __future__ import annotations

from decimal import Decimal

import pytest
from django.test import Client
from django.urls import reverse

from applications.med_foods.service_api import FoodService, RecipeInput
from skeleton.service_api import Conflict, InvalidInput, NotFound

from ..calc.shopping import ShoppingError, ShoppingItem, ShoppingRecipe, shopping_list
from ..service_api import PlanItemInput, PlanService
from .helpers import admin_trail
from .test_plans import _draft
from .test_plans import plan_setup as plan_setup


def test_rf22_list_for_days_with_recipes_groups_and_measures():
    rice = ShoppingItem("g:rice", "Arroz", "cereals", Decimal(100))
    pasta = ShoppingItem("g:pasta", "Macarrão", "cereals", Decimal(90), "Escumadeira", Decimal(45))
    soup = ShoppingItem("r:soup", "Sopa", "", Decimal(300))
    recipe = ShoppingRecipe(
        Decimal(600),
        (
            ShoppingItem("g:rice", "Arroz", "cereals", Decimal(60)),
            ShoppingItem("g:carrot", "Cenoura", "vegetables", Decimal(101)),
        ),
    )
    result = shopping_list(
        (rice, pasta, soup, ShoppingItem("r:gone", "Torta", "", Decimal(50))),
        days=7,
        recipes={"r:soup": recipe},
        group_order=("vegetables", "cereals"),
    )
    assert [group.group_code for group in result.groups] == ["vegetables", "cereals", ""]
    lines = {line.ref: line for group in result.groups for line in group.lines}
    # Rice: 100 g a day plus half of the recipe's 60 g, for 7 days.
    assert lines["g:rice"].grams == Decimal(910) and lines["g:rice"].from_recipe
    assert lines["g:rice"].measure_count is None  # one use in grams, one in the recipe
    # Carrot: 50.5 g a day → 353.5 g, rounded up.
    assert lines["g:carrot"].grams == Decimal(354)
    assert (lines["g:pasta"].measure_label, lines["g:pasta"].measure_count) == ("Escumadeira", Decimal(14))
    assert [line.name for line in result.groups[1].lines] == ["Arroz", "Macarrão"]
    assert result.missing_recipes == ("Torta",) and lines["r:gone"].grams == Decimal(350)
    half = shopping_list((ShoppingItem("g:x", "X", "", Decimal(10), "Colher", Decimal(15)),), days=1, recipes={})
    assert half.groups[0].lines[0].measure_count == Decimal("1.0")
    for days in (0, 32, True):
        with pytest.raises(ShoppingError):
            shopping_list((rice,), days=days, recipes={})


@pytest.fixture
def final_plan(plan_setup):
    clinic, chart, foods = plan_setup
    with clinic.as_user(clinic.a.nutritionist) as actor:
        recipe = FoodService().create_recipe(actor=actor, data=RecipeInput(name="Arroz-doce", servings=2))
        recipe = FoodService().add_recipe_item(
            actor=actor, recipe_id=recipe.sysid, ref=foods["rice"].ref, grams=Decimal(60), expected_revision=1
        )
        recipe = FoodService().add_recipe_item(
            actor=actor, recipe_id=recipe.sysid, ref=foods["milk"].ref, grams=Decimal(140), expected_revision=2
        )
        info = _draft(actor, chart)
        meal = info.meals[0].sysid
        for data in (
            PlanItemInput(foods["rice"].ref, Decimal("150")),
            PlanItemInput(recipe.ref, Decimal("1"), measure="serving"),
            PlanItemInput(foods["pasta"].ref, Decimal("2"), measure="serving"),
        ):
            info = PlanService().add_item(
                actor=actor, plan_id=info.header.sysid, meal_id=meal, data=data, expected_revision=info.header.revision
            )
        draft = info
        with pytest.raises(Conflict) as not_final:
            PlanService().shopping_list(actor=actor, plan_id=draft.header.sysid)
        assert not_final.value.code == "draft"
        final = PlanService().finalize(actor=actor, plan_id=info.header.sysid, expected_revision=info.header.revision)
    return clinic, chart, foods, recipe, final


def test_rf22_service_opens_the_recipe_and_records_the_read(final_plan):
    clinic, chart, foods, recipe, final = final_plan
    with clinic.as_user(clinic.a.nutritionist) as actor:
        result = PlanService().shopping_list(actor=actor, plan_id=final.header.sysid, days=7)
        with pytest.raises(InvalidInput):
            PlanService().shopping_list(actor=actor, plan_id=final.header.sysid, days=40)
    lines = {line.name: line for group in result.groups for line in group.lines}
    # Rice: 150 g + half of the recipe's 60 g, a day, for a week; milk only from the recipe.
    assert lines["Arroz da casa"].grams == Decimal(1260) and lines["Arroz da casa"].from_recipe
    assert lines["Leite integral da casa"].grams == Decimal(490)
    assert (lines["Macarrão da casa"].measure_count, lines["Macarrão da casa"].measure_label) == (
        Decimal(14),
        "Escumadeira",
    )
    assert "Arroz-doce" not in lines and result.missing_recipes == () and result.changed_recipes == ()
    assert {group.code for group in result.groups} == {"cereals", "dairy"}
    assert all(group.name for group in result.groups)
    rows = admin_trail(clinic, chart.sysid, page_size=100)
    assert ("page_med_nutrition_shopping", "med_nutrition.mealplan") in {(r.via, r.target_table) for r in rows}
    # The recipe changes after the plan: the list opens it as it is now and says so.
    with clinic.as_user(clinic.a.nutritionist) as actor:
        FoodService().update_recipe(
            actor=actor, recipe_id=recipe.sysid, data=RecipeInput(name="Arroz-doce", servings=4), expected_revision=3
        )
        again = PlanService().shopping_list(actor=actor, plan_id=final.header.sysid, days=1)
    assert again.changed_recipes == ("Arroz-doce",)


def test_rf22_reception_and_organization_b_get_not_found(final_plan):
    clinic, _chart, _foods, _recipe, final = final_plan
    for user, organization in ((clinic.a.reception, None), (clinic.b.nutritionist, clinic.org_b)):
        with clinic.as_user(user, organization) as actor, pytest.raises(NotFound):
            PlanService().shopping_list(actor=actor, plan_id=final.header.sysid)


def test_rf22_the_printing_page(final_plan):
    clinic, _chart, _foods, _recipe, final = final_plan
    address = reverse("med_nutrition:plan_shopping", args=(clinic.a.pk, final.header.sysid))
    client = Client()
    client.force_login(clinic.a.nutritionist)
    page = client.get(address, {"days": "14"})
    assert page.status_code == 200 and page.context["info"].days == 14
    body = page.content.decode()
    assert "Arroz da casa" in body and "Escumadeira" in body
    assert "Arroz da casa" not in page.context["request"].path and "<title>Lista de compras" in body
    assert client.get(address, {"days": "999"}).context["info"].days == 7
    plan_page = client.get(reverse("med_nutrition:plan", args=(clinic.a.pk, final.header.sysid)))
    assert address in plan_page.content.decode()
    client.force_login(clinic.a.reception)
    assert client.get(address).status_code == 404
