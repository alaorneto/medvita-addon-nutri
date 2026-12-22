"""Pages of the food app: who sees what, the search by POST and the label converted to 100 g."""

from __future__ import annotations

import re
from decimal import Decimal
from pathlib import Path

import pytest
from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound

from ..service_api import FoodService, source_label
from .helpers import food_input, setup_library

TEMPLATES = Path(__file__).resolve().parents[1] / "templates"
DATA = Path(__file__).resolve().parent / "data"


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def url(name, side, *args):
    return reverse(f"med_foods:{name}", args=(side.pk, *args))


def test_the_administrator_sets_up_the_library_with_the_profile_groups(clinic):
    side = clinic.a
    admin = client_for(side.admin)
    # Without a library the menu leads to the settings, which lead to the access.
    page = admin.get(url("home", side), follow=True)
    assert page.redirect_chain[-1][0] == url("settings", side)
    assert url("settings_access", side).encode() in page.content
    form = admin.get(url("setup", side), follow=True).context["form"]
    checked = set(form["member_groups"].value())
    assert {str(side.groups["professionals"]), str(side.groups["physicians"])} <= checked
    assert str(side.groups["reception"]) not in checked
    response = admin.post(url("settings_access", side), {"member_groups": sorted(checked)})
    assert response.status_code == 302
    with clinic.as_user(side.nutritionist) as actor:
        assert FoodService().library(actor=actor).writable
    assert client_for(side.reception).get(url("settings_access", side)).status_code == 404
    assert admin.get(url("screen_library", side))["Location"] == url("settings", side)


def test_the_tables_stay_in_the_settings_of_nutrition(clinic):
    setup_library(clinic)
    for name in ("settings", "settings_access"):
        page = client_for(clinic.a.admin).get(url(name, clinic.a))
        assert page.status_code == 200
        labels = [str(tab["label"]) for tab in page.context["settings_current"]["tabs"]]
        assert labels == ["Nutrição", "Lista do nutricionista", "Validação", "Alimentos", "Quem usa"]
        assert [str(tab["label"]) for tab in page.context["settings_current"]["tabs"] if tab["current"]] == [
            "Alimentos"
        ]
        assert "Voltar para a organização" in page.content.decode()


def test_the_access_changes_after_the_setup(clinic):
    service = FoodService()
    with clinic.as_user(clinic.a.admin) as admin, pytest.raises(NotFound):
        service.access_groups(actor=admin)
    setup_library(clinic)
    setup_library(clinic, clinic.b)
    professionals, reception = clinic.a.groups["professionals"], clinic.a.groups["reception"]
    with clinic.as_user(clinic.a.admin) as admin:
        assert service.access_groups(actor=admin) == (professionals,)
        with pytest.raises(Conflict):
            service.set_access_groups(actor=admin, group_ids=(reception,), expected_group_ids=())
        with pytest.raises(InvalidInput):
            service.set_access_groups(
                actor=admin, group_ids=(clinic.b.groups["reception"],), expected_group_ids=(professionals,)
            )
    with clinic.as_user(clinic.a.nutritionist) as actor, pytest.raises(Forbidden):
        service.set_access_groups(actor=actor, group_ids=(), expected_group_ids=(professionals,))
    address, admin = url("settings_access", clinic.a), client_for(clinic.a.admin)
    stale = admin.post(address, {"member_groups": [str(reception)], "shown": ""}, follow=True)
    assert stale.context["shown"] == str(professionals)
    assert admin.post(address, {"member_groups": [str(reception)], "shown": str(professionals)}).status_code == 302
    # The group left out loses it at once; the other clinic keeps its own groups.
    with clinic.as_user(clinic.a.nutritionist) as actor, pytest.raises(NotFound):
        service.library(actor=actor)
    with clinic.as_user(clinic.b.admin, clinic.b.organization) as other:
        assert service.access_groups(actor=other) == (clinic.b.groups["professionals"],)


def test_an_empty_search_offers_to_register_the_typed_name(clinic):
    setup_library(clinic)
    nutritionist = client_for(clinic.a.nutritionist)
    page = nutritionist.post(url("food_search", clinic.a), {"q": "iogurte marca x"})
    text = page.content.decode()
    assert "Nenhum alimento com o nome &quot;iogurte marca x&quot;" in text or "iogurte marca x" in text
    assert url("custom_food_new", clinic.a) in text and 'name="action" value="name"' in text
    form = nutritionist.post(url("custom_food_new", clinic.a), {"action": "name", "name": "iogurte marca x"})
    assert form.status_code == 200 and form.context["form"]["name"].value() == "iogurte marca x"
    assert not form.context["form"].errors
    # The first row of values has the energy and the macronutrients.
    assert list(form.context["form"].fields)[6:10] == ["energy_kcal", "protein_g", "carbohydrate_g", "lipid_g"]


def test_one_row_of_tabs_in_the_nutrition_area(clinic):
    setup_library(clinic)
    nutritionist = client_for(clinic.a.nutritionist)
    for name, current in (("food_search", "Alimentos"), ("custom_foods", "Alimentos"), ("recipes", "Receitas")):
        tabs = nutritionist.get(url(name, clinic.a)).context["tabs"]
        assert [tab["label"] for tab in tabs if tab["current"]] == [current]
        assert [tab["label"] for tab in tabs][:2] == ["Alimentos", "Receitas"]  # no nutrition workspace yet
    with clinic.as_user(clinic.a.reception) as actor:
        assert FoodService().library_tabs(actor=actor) == ()


def test_the_source_reads_like_a_table():
    assert source_label("taco", "taco-4ed") == "TACO 4ed"
    assert source_label("custom", "custom-r3") == "Da clínica"


def test_who_sees_the_pages(clinic, subtests):
    setup_library(clinic)
    with clinic.as_user(clinic.a.nutritionist) as actor:
        own = FoodService().create_custom_food(actor=actor, data=food_input())
    pages = (
        ("food_search", ()),
        ("custom_foods", ()),
        ("custom_food", (own.sysid,)),
        ("custom_food_edit", (own.sysid,)),
        ("custom_food_new", ()),
    )
    for name, args in pages:
        with subtests.test(page=name):
            assert client_for(clinic.a.nutritionist).get(url(name, clinic.a, *args)).status_code == 200
            assert client_for(clinic.a.reception).get(url(name, clinic.a, *args)).status_code == 404
    with subtests.test(page="other organization"):
        setup_library(clinic, clinic.b)
        other = client_for(clinic.b.nutritionist)
        assert other.get(url("custom_food", clinic.b, own.sysid)).status_code == 404
        assert other.get(url("custom_food_edit", clinic.b, own.sysid)).status_code == 404


def test_search_goes_by_post_and_lists_the_foods(clinic):
    call_command(
        "load_food_table", "taco", str(DATA / "taco_sample.csv"), "--version", "taco-4ed", "--confirm", verbosity=0
    )
    setup_library(clinic)
    nutritionist = client_for(clinic.a.nutritionist)
    page = nutritionist.get(url("food_search", clinic.a) + "?q=arroz")
    assert page.status_code == 200 and not page.context["searched"]  # a term in the URL is ignored
    assert b'method="post"' in page.content
    page = nutritionist.post(url("food_search", clinic.a), {"q": "arroz", "source": "", "group": ""})
    assert page.status_code == 200
    names = [row["hit"].name for row in page.context["rows"]]
    assert names == ["Arroz, integral, cozido", "Arroz, tipo 1, cozido"]
    food_page = nutritionist.get(page.context["rows"][0]["url"])
    assert food_page.status_code == 200 and "Não analisado".encode() in food_page.content


def test_a_label_is_converted_from_the_serving_to_100g(clinic):
    setup_library(clinic)
    nutritionist = client_for(clinic.a.nutritionist)
    data = {
        "label_source": "label",
        "name": "Biscoito integral",
        "brand": "Marca X",
        "group_code": "",
        "serving_grams": "30",
        "serving_label": "6 biscoitos",
        "energy_kcal": "120",
        "carbohydrate_g": "19,5",
        "protein_g": "2,1",
        "sodium_mg": "95",
    }
    response = nutritionist.post(url("custom_food_new", clinic.a), data)
    assert response.status_code == 302
    with clinic.as_user(clinic.a.nutritionist) as actor:
        (food,) = FoodService().custom_foods(actor=actor)
    values = dict(food.nutrients)
    assert values["energy_kcal"] == Decimal("400")
    assert values["carbohydrate_g"] == Decimal("65")
    assert values["protein_g"] == Decimal("7")
    assert values["sodium_mg"] == Decimal("316.667")
    assert "fiber_g" not in values
    assert food.label_source == "label" and food.serving_grams == Decimal(30)
    refused = nutritionist.post(url("custom_food_new", clinic.a), {**data, "serving_grams": ""})
    assert refused.status_code == 400 and "serving_grams" in refused.context["form"].errors


def test_editing_with_a_stale_revision_does_not_overwrite(clinic):
    setup_library(clinic)
    with clinic.as_user(clinic.a.nutritionist) as actor:
        own = FoodService().create_custom_food(actor=actor, data=food_input())
        FoodService().update_custom_food(actor=actor, food_id=own.sysid, data=food_input("Outro"), expected_revision=1)
    nutritionist = client_for(clinic.a.nutritionist)
    data = {"label_source": "manual", "name": "Meu nome", "energy_kcal": "200", "revision": "1"}
    response = nutritionist.post(url("custom_food_edit", clinic.a, own.sysid), data)
    assert response.status_code == 302 and response["Location"].endswith("/edit/")
    with clinic.as_user(clinic.a.nutritionist) as actor:
        assert FoodService().custom_food(actor=actor, food_id=own.sysid).name == "Outro"


@pytest.mark.parametrize("path", sorted(TEMPLATES.rglob("*.html")), ids=lambda path: path.name)
def test_templates_use_only_core_components(path):
    text = path.read_text(encoding="utf-8")
    assert "style=" not in text
    assert not re.search(r"\son[a-z]+=", text)
    assert "<script" not in text
    assert "|safe" not in text
    for table in re.findall(r"<table[^>]*>", text):
        assert "aria-label" in table
    assert text.count('class="table-scroll table-stack') == text.count("<table")
