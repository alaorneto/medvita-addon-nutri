"""Meal plans: meals and photographed items with the plan's revision as CAS, totals, substitutes, alerts,
the change of the food table, the seal in three levels, templates and the document of the chart."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from applications.med_foods.service_api import CustomFoodInput, FoodService
from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound
from skeleton.testing.service_api import assert_service_contract

from ..service_api import PlanItemInput, PlanService, TemplateService
from .helpers import patient_with_chart, save_profile, setup_workspace

MILK = (("energy_kcal", Decimal("61")), ("lipid_g", Decimal("3.2")), ("protein_g", Decimal("3.2")))
RICE = (("carbohydrate_g", Decimal("28")), ("energy_kcal", Decimal("128")), ("protein_g", Decimal("2.5")))
PASTA = (("energy_kcal", Decimal("102")),)


def service():
    return PlanService()


@pytest.fixture
def plan_setup(clinic):
    from django.core.management import call_command

    call_command("load_food_groups", "--version", "v1", "--confirm", verbosity=0)
    setup_workspace(clinic)
    with clinic.as_user(clinic.a.admin) as admin:
        FoodService().setup(
            actor=admin, member_group_ids=(clinic.a.groups["professionals"],), idempotency_key="library"
        )
    _patient, chart = patient_with_chart(clinic, birth_date=date(1990, 6, 1), sex="female")
    foods = {}
    with clinic.as_user(clinic.a.nutritionist) as actor:
        for key, name, nutrients, group in (
            ("milk", "Leite integral da casa", MILK, "dairy"),
            ("rice", "Arroz da casa", RICE, "cereals"),
            ("pasta", "Macarrão da casa", PASTA, "cereals"),
        ):
            foods[key] = FoodService().create_custom_food(
                actor=actor,
                data=CustomFoodInput(
                    name=name,
                    group_code=group,
                    nutrients=nutrients,
                    serving_grams=Decimal("45") if key == "pasta" else None,
                    serving_label="Escumadeira" if key == "pasta" else "",
                ),
            )
    return clinic, chart, foods


def _draft(actor, chart, **values):
    values.setdefault("idempotency_key", "p1")
    info = service().draft(actor=actor, chart_id=chart.sysid, **values)
    return service().add_meal(
        actor=actor, plan_id=info.header.sysid, label="Almoço", expected_revision=info.header.revision
    )


def test_service_contracts():
    assert_service_contract(PlanService)
    assert_service_contract(TemplateService)


def test_items_totals_and_the_plan_revision_as_cas(plan_setup):
    clinic, chart, foods = plan_setup
    with clinic.as_user(clinic.a.nutritionist) as actor:
        info = _draft(actor, chart, title="Plano de manutenção", target_kcal=2000, target_macros=(("protein_g", 80),))
        assert info.header.code.startswith("P") and info.sex == "female"
        meal = info.meals[0]
        info = service().add_item(
            actor=actor,
            plan_id=info.header.sysid,
            meal_id=meal.sysid,
            data=PlanItemInput(foods["rice"].ref, Decimal("150")),
            expected_revision=info.header.revision,
        )
        stale = info.header.revision
        info = service().add_item(
            actor=actor,
            plan_id=info.header.sysid,
            meal_id=meal.sysid,
            data=PlanItemInput(foods["milk"].ref, Decimal("200")),
            expected_revision=stale,
        )
        # Two edits with the same revision: one winner only.
        with pytest.raises(Conflict) as lost:
            service().add_item(
                actor=actor,
                plan_id=info.header.sysid,
                meal_id=meal.sysid,
                data=PlanItemInput(foods["milk"].ref, Decimal("100")),
                expected_revision=stale,
            )
        assert lost.value.code == "stale_revision"
        totals = service().totals(actor=actor, plan_id=info.header.sysid)
        day = dict(totals.day)
        assert day["energy_kcal"] == Decimal("192") + Decimal("122")
        assert dict(totals.target_percent) == {"energy_kcal": Decimal("15.7"), "protein_g": Decimal("12.7")}
        assert {item.nutrient: item.status for item in totals.dri}["carbohydrate_g"] == "incomplete"
        # Move the milk up, copy the meal, move the item to the copy.
        milk = info.meals[0].items[1]
        info = service().move_item(
            actor=actor,
            plan_id=info.header.sysid,
            item_id=milk.sysid,
            direction="up",
            expected_revision=info.header.revision,
        )
        assert [item.food_name for item in info.meals[0].items] == ["Leite integral da casa", "Arroz da casa"]
        info = service().copy_meal(
            actor=actor, plan_id=info.header.sysid, meal_id=meal.sysid, expected_revision=info.header.revision
        )
        assert len(info.meals) == 2 and len(info.meals[1].items) == 2
        info = service().move_item(
            actor=actor,
            plan_id=info.header.sysid,
            item_id=info.meals[0].items[0].sysid,
            meal_id=info.meals[1].sysid,
            expected_revision=info.header.revision,
        )
        assert (len(info.meals[0].items), len(info.meals[1].items)) == (1, 3)
        info = service().remove_meal(
            actor=actor, plan_id=info.header.sysid, meal_id=info.meals[1].sysid, expected_revision=info.header.revision
        )
        assert len(info.meals) == 1
        with pytest.raises(InvalidInput):
            service().draft(actor=actor, chart_id=chart.sysid, kind="mixed", idempotency_key="bad")


def test_rf21_a_recipe_is_an_item_with_its_photograph(plan_setup):
    from applications.med_foods.service_api import RecipeInput

    clinic, chart, foods = plan_setup
    with clinic.as_user(clinic.a.nutritionist) as actor:
        recipe = FoodService().create_recipe(actor=actor, data=RecipeInput(name="Arroz com leite", servings=2))
        recipe = FoodService().add_recipe_item(
            actor=actor, recipe_id=recipe.sysid, ref=foods["rice"].ref, grams=Decimal(100), expected_revision=1
        )
        recipe = FoodService().add_recipe_item(
            actor=actor,
            recipe_id=recipe.sysid,
            ref=foods["milk"].ref,
            grams=Decimal(100),
            expected_revision=recipe.revision,
        )
        assert recipe.serving_grams == Decimal(100)
        info = _draft(actor, chart)
        info = service().add_item(
            actor=actor,
            plan_id=info.header.sysid,
            meal_id=info.meals[0].sysid,
            data=PlanItemInput(recipe.ref, Decimal("1"), measure="serving"),
            expected_revision=info.header.revision,
        )
        (item,) = info.meals[0].items
        assert (item.food_name, item.grams, item.source_code) == ("Arroz com leite", Decimal(100), "custom")
        assert dict(service().totals(actor=actor, plan_id=info.header.sysid).day)["energy_kcal"] == Decimal("94.5")
        # The recipe changes; the item keeps what it photographed (RN-06).
        FoodService().update_recipe(
            actor=actor,
            recipe_id=recipe.sysid,
            data=RecipeInput(name="Arroz com leite", servings=4),
            expected_revision=recipe.revision,
        )
        again = service().plan(actor=actor, plan_id=info.header.sysid)
        assert again.meals[0].items[0].grams == Decimal(100)
        assert dict(service().totals(actor=actor, plan_id=info.header.sysid).day)["energy_kcal"] == Decimal("94.5")


def test_finalized_does_not_change_in_three_levels(plan_setup):
    from django.db import DatabaseError, connection, transaction

    from ..models import MealItem

    clinic, chart, foods = plan_setup
    with clinic.as_user(clinic.a.nutritionist) as actor:
        info = _draft(actor, chart)
        with pytest.raises(Conflict) as empty:
            service().finalize(actor=actor, plan_id=info.header.sysid, expected_revision=info.header.revision)
        assert empty.value.code == "empty"
        info = service().add_item(
            actor=actor,
            plan_id=info.header.sysid,
            meal_id=info.meals[0].sysid,
            data=PlanItemInput(foods["rice"].ref, Decimal("150")),
            expected_revision=info.header.revision,
        )
        final = service().finalize(actor=actor, plan_id=info.header.sysid, expected_revision=info.header.revision)
        assert final.sealed and final.header.status == "final"
        # 1. the service
        with pytest.raises(Conflict) as sealed:
            service().set_targets(
                actor=actor, plan_id=final.header.sysid, target_kcal=1500, expected_revision=final.header.revision
            )
        assert sealed.value.code == "final"
        # 2. the model
        item = MealItem.objects.get(pk=final.meals[0].items[0].sysid)
        item.quantity = Decimal("1")
        with pytest.raises(Exception) as refused, transaction.atomic():
            item.save()
        assert type(refused.value).__name__ == "RecordSealed"
        # 3. SQL
        for statement in (
            "UPDATE med_nutrition_mealplan SET title = 'x' WHERE sysid = %s",
            "UPDATE med_nutrition_meal SET label = 'x' WHERE plan_id = %s",
            "UPDATE med_nutrition_mealitem SET quantity = 1 WHERE plan_id = %s",
        ):
            with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
                cursor.execute(statement, [str(final.header.sysid)])
        archived = service().archive(actor=actor, plan_id=final.header.sysid, expected_revision=final.header.revision)
        assert archived.header.status == "archived" and archived.sealed
        copy = service().supersede(actor=actor, plan_id=final.header.sysid, idempotency_key="p2")
        assert copy.supersedes_id == final.header.sysid and not copy.sealed
        assert [item.food_name for meal in copy.meals for item in meal.items] == ["Arroz da casa"]


def test_conjunction_and_only_the_author_writes(plan_setup):
    clinic, chart, foods = plan_setup
    with clinic.as_user(clinic.a.nutritionist) as actor:
        info = _draft(actor, chart)
    with clinic.as_user(clinic.a.nutrologist) as actor:
        assert service().plan(actor=actor, plan_id=info.header.sysid).writable is False
        with pytest.raises(Forbidden):
            service().add_meal(
                actor=actor, plan_id=info.header.sysid, label="Ceia", expected_revision=info.header.revision
            )
    for user in (clinic.a.reception, clinic.a.finance):
        with clinic.as_user(user) as actor, pytest.raises(NotFound):
            service().plan(actor=actor, plan_id=info.header.sysid)
    with clinic.as_user(clinic.b.nutritionist, clinic.b.organization) as actor, pytest.raises(NotFound):
        service().totals(actor=actor, plan_id=info.header.sysid)


def test_free_plan_has_text_and_no_items(plan_setup):
    clinic, chart, foods = plan_setup
    with clinic.as_user(clinic.a.nutritionist) as actor:
        info = service().draft(actor=actor, chart_id=chart.sysid, kind="free", idempotency_key="f1")
        info = service().add_meal(
            actor=actor,
            plan_id=info.header.sysid,
            label="Café da manhã",
            free_text="Pão com ovo e café sem açúcar.",
            expected_revision=info.header.revision,
        )
        with pytest.raises(Conflict) as free:
            service().add_item(
                actor=actor,
                plan_id=info.header.sysid,
                meal_id=info.meals[0].sysid,
                data=PlanItemInput(foods["rice"].ref, Decimal("10")),
                expected_revision=info.header.revision,
            )
        assert free.value.code == "free"
        final = service().finalize(actor=actor, plan_id=info.header.sysid, expected_revision=info.header.revision)
        assert final.sealed


def test_rf23_milk_allergy_alert_and_acknowledgement(plan_setup):
    from applications.med_records.service_api import RecordsService

    clinic, chart, foods = plan_setup
    save_profile(clinic, clinic.a, clinic.a.nutritionist, chart.sysid, restrictions=("gluten",))
    with clinic.as_user(clinic.a.nutritionist) as actor:
        RecordsService().add_allergy(
            actor=actor, chart_id=chart.sysid, substance="Leite de vaca", severity="severe", idempotency_key="al1"
        )
        info = _draft(actor, chart)
        info = service().add_item(
            actor=actor,
            plan_id=info.header.sysid,
            meal_id=info.meals[0].sysid,
            data=PlanItemInput(foods["milk"].ref, Decimal("200")),
            expected_revision=info.header.revision,
        )
        (alert,) = service().alerts(actor=actor, plan_id=info.header.sysid)
        assert alert.serious and alert.group == "milk" and alert.cause == "Leite de vaca"
        assert alert.food_name == "Leite integral da casa" and alert.item_id == info.meals[0].items[0].sysid
        with pytest.raises(Conflict) as refused:
            service().finalize(actor=actor, plan_id=info.header.sysid, expected_revision=info.header.revision)
        assert refused.value.code == "alerts"
        final = service().finalize(
            actor=actor, plan_id=info.header.sysid, acknowledge_alerts=True, expected_revision=info.header.revision
        )
        assert final.acknowledged_alerts == (alert.code,)


def test_substitutes_by_group_and_by_energy(plan_setup):
    clinic, chart, foods = plan_setup
    with clinic.as_user(clinic.a.nutritionist) as actor:
        info = _draft(actor, chart)
        info = service().add_item(
            actor=actor,
            plan_id=info.header.sysid,
            meal_id=info.meals[0].sysid,
            data=PlanItemInput(foods["rice"].ref, Decimal("150")),
            expected_revision=info.header.revision,
        )
        item = info.meals[0].items[0]
        (pasta,) = service().suggest_substitutes(actor=actor, plan_id=info.header.sysid, item_id=item.sysid)
        assert (pasta.ref, pasta.measure_label, pasta.quantity) == (foods["pasta"].ref, "Escumadeira", Decimal("4.0"))
        by_energy = service().suggest_substitutes(
            actor=actor, plan_id=info.header.sysid, item_id=item.sysid, basis="kcal", query="leite"
        )
        assert [option.ref for option in by_energy] == [foods["milk"].ref]
        with pytest.raises(InvalidInput):
            service().suggest_substitutes(actor=actor, plan_id=info.header.sysid, item_id=item.sysid, basis="kcal")
        info = service().add_substitute(
            actor=actor,
            plan_id=info.header.sysid,
            item_id=item.sysid,
            data=PlanItemInput(pasta.ref, pasta.quantity, measure=pasta.measure_key),
            basis="group",
            expected_revision=info.header.revision,
        )
        (substitute,) = info.meals[0].items[0].substitutes
        assert substitute.grams == Decimal("180") and substitute.basis == "group"
        with pytest.raises(InvalidInput):
            service().add_substitute(
                actor=actor,
                plan_id=info.header.sysid,
                item_id=item.sysid,
                data=PlanItemInput(foods["rice"].ref, Decimal("10")),
                basis="group",
                expected_revision=info.header.revision,
            )
        final = service().finalize(actor=actor, plan_id=info.header.sysid, expected_revision=info.header.revision)
        with pytest.raises(Conflict):
            service().remove_substitute(
                actor=actor,
                plan_id=final.header.sysid,
                substitute_id=substitute.sysid,
                expected_revision=final.header.revision,
            )


def test_templates_personal_and_of_the_clinic(plan_setup):
    clinic, chart, foods = plan_setup
    with clinic.as_user(clinic.a.nutritionist) as actor:
        info = _draft(actor, chart, title="Do paciente", target_kcal=1800)
        info = service().add_item(
            actor=actor,
            plan_id=info.header.sysid,
            meal_id=info.meals[0].sysid,
            data=PlanItemInput(foods["pasta"].ref, Decimal("2"), measure="serving"),
            expected_revision=info.header.revision,
        )
        shared = TemplateService().create_from_plan(
            actor=actor, plan_id=info.header.sysid, name="Hipertrofia", tags=("treino",), idempotency_key="t1"
        )
        personal = TemplateService().create_from_plan(
            actor=actor, plan_id=info.header.sysid, name="Meu modelo", personal=True, idempotency_key="t2"
        )
        assert (shared.meal_count, shared.item_count, personal.personal) == (1, 1, True)
        from_template = service().draft(
            actor=actor, chart_id=chart.sysid, template_id=shared.sysid, idempotency_key="p9"
        )
        assert from_template.origin == "template" and from_template.header.title == ""  # nothing of the patient
        (item,) = from_template.meals[0].items
        assert (item.food_name, item.measure_label, item.grams) == ("Macarrão da casa", "Escumadeira", Decimal("90"))
        updated = TemplateService().update(
            actor=actor,
            template_id=shared.sysid,
            name="Hipertrofia",
            is_active=False,
            expected_revision=shared.revision,
        )
        assert not updated.is_active
        assert {item.name for item in TemplateService().templates(actor=actor)} == {"Meu modelo"}
    with clinic.as_user(clinic.a.nutrologist) as actor:
        names = {item.name for item in TemplateService().templates(actor=actor, include_inactive=True)}
        assert names == {"Hipertrofia"}  # another person's personal template is never visible
        with pytest.raises(NotFound):
            service().draft(actor=actor, chart_id=chart.sysid, template_id=personal.sysid, idempotency_key="x")


def test_issue_the_plan_as_a_document_of_the_chart(plan_setup):
    from applications.med_records.service_api import RecordsService

    from ..models import MealPlan
    from ..plans import meal_plan_text
    from ..service_api import plan_of_document

    clinic, chart, foods = plan_setup
    with clinic.as_user(clinic.a.nutritionist) as actor:
        info = _draft(actor, chart, title="Plano de verão", target_kcal=1800, target_macros=(("protein_g", 90),))
        info = service().add_item(
            actor=actor,
            plan_id=info.header.sysid,
            meal_id=info.meals[0].sysid,
            data=PlanItemInput(foods["pasta"].ref, Decimal("2"), measure="serving", note="Sem molho"),
            expected_revision=info.header.revision,
        )
        with pytest.raises(Conflict) as draft:
            service().issue_document(actor=actor, plan_id=info.header.sysid)
        assert draft.value.code == "draft"
        final = service().finalize(actor=actor, plan_id=info.header.sysid, expected_revision=info.header.revision)
        issued = service().issue_document(actor=actor, plan_id=final.header.sysid)
        assert issued.document_id is not None
        assert service().issue_document(actor=actor, plan_id=final.header.sysid).document_id == issued.document_id
        document = RecordsService().document(actor=actor, document_id=issued.document_id)
        assert document.header.issued and document.header.kind == "med_nutrition.meal_plan"
        row = MealPlan.objects.get(pk=final.header.sysid)
        assert document.body == meal_plan_text(row) == meal_plan_text(MealPlan.objects.get(pk=final.header.sysid))
        assert "- Macarrão da casa: 2 Escumadeira (90 g). Sem molho" in document.body
        assert "Meta: 1800 kcal/dia (proteína 90 g)" in document.body
        assert RecordsService().verify_document(actor=actor, document_id=issued.document_id).valid
        assert plan_of_document(actor=actor, document_id=issued.document_id).sysid == final.header.sysid
    with clinic.as_user(clinic.a.reception) as actor:
        assert plan_of_document(actor=actor, document_id=issued.document_id) is None


def test_rn05_change_of_the_food_table_reports_before_writing(plan_setup, tmp_path):
    from pathlib import Path

    from django.core.management import call_command

    clinic, chart, foods = plan_setup
    data = Path(__file__).resolve().parents[2] / "med_foods" / "tests" / "data"
    call_command(
        "load_food_table", "taco", str(data / "taco_sample.csv"), "--version", "taco-4ed", "--confirm", verbosity=0
    )
    header = (data / "pof_sample.csv").read_text(encoding="utf-8").splitlines()[0]
    pof = tmp_path / "pof.csv"
    pof.write_text(header + "\n9000001;Banana, prata, crua;fruits;;98;1,3;0,1;26,0;2,0;8;0,4;0\n", encoding="utf-8")
    call_command("load_food_table", "pof", str(pof), "--version", "pof-test", "--confirm", verbosity=0)
    with clinic.as_user(clinic.a.nutritionist) as actor:
        info = _draft(actor, chart, food_source="taco")
        assert (info.food_source_code, info.food_source_version) == ("taco", "taco-4ed")
        meal = info.meals[0].sysid
        for term in ("banana prata", "feijao carioca"):
            (hit,) = FoodService().search(actor=actor, query=term, sources=("taco",), include_own=False)
            info = service().add_item(
                actor=actor,
                plan_id=info.header.sysid,
                meal_id=meal,
                data=PlanItemInput(hit.ref, Decimal("100")),
                expected_revision=info.header.revision,
            )
        info = service().add_item(
            actor=actor,
            plan_id=info.header.sysid,
            meal_id=meal,
            data=PlanItemInput(foods["rice"].ref, Decimal("50")),
            expected_revision=info.header.revision,
        )
        (pof_banana,) = FoodService().search(actor=actor, query="banana", sources=("pof",), include_own=False)
        with pytest.raises(InvalidInput) as other_table:
            service().add_item(
                actor=actor,
                plan_id=info.header.sysid,
                meal_id=meal,
                data=PlanItemInput(pof_banana.ref, Decimal("100")),
                expected_revision=info.header.revision,
            )
        assert "food_ref" in other_table.value.errors
        report = service().change_food_source(
            actor=actor, plan_id=info.header.sysid, food_source="pof", expected_revision=info.header.revision
        )
        assert [row.food_name for row in report.matched] == ["Banana, prata, crua"]
        assert [row.food_name for row in report.unmatched] == ["Feijão, carioca, cozido"]
        assert report.unchanged == 1 and not report.applied
        unchanged = service().plan(actor=actor, plan_id=info.header.sysid)
        assert unchanged.header.revision == info.header.revision and unchanged.food_source_code == "taco"
        with pytest.raises(Conflict):
            service().change_food_source(
                actor=actor, plan_id=info.header.sysid, food_source="pof", confirm=True, expected_revision=1
            )
        applied = service().change_food_source(
            actor=actor,
            plan_id=info.header.sysid,
            food_source="pof",
            confirm=True,
            expected_revision=info.header.revision,
        )
        assert applied.applied
        after = service().plan(actor=actor, plan_id=info.header.sysid)
        items = {item.food_name: item for item in after.meals[0].items}
        assert items["Banana, prata, crua"].source_code == "pof" and items["Banana, prata, crua"].grams == Decimal(
            "100"
        )
        assert items["Feijão, carioca, cozido"].source_mismatch
        assert items["Arroz da casa"].source_code == "custom" and after.food_source_code == "pof"


def test_pages_build_finalize_issue_and_print_a_plan_without_script(plan_setup):
    from django.test import Client
    from django.urls import reverse

    clinic, chart, foods = plan_setup
    client = Client()
    client.force_login(clinic.a.nutritionist)
    new = reverse("med_nutrition:plan_new", args=(clinic.a.pk, chart.sysid))
    assert client.get(new).status_code == 200
    started = client.post(new, {"kind": "calculated", "title": "", "food_source": "", "target_kcal": "2000"})
    assert started.status_code == 302
    edit = started["Location"]
    plan_id = edit.rstrip("/").split("/")[-2]
    page = client.get(edit)
    assert page.status_code == 200 and "no-store" in page["Cache-Control"]

    def current():
        with clinic.as_user(clinic.a.nutritionist) as actor:
            return service().plan(actor=actor, plan_id=plan_id)

    assert (
        client.post(
            edit, {"action": "add_meal", "label": "Almoço", "time": "12:00", "revision": current().header.revision}
        ).status_code
        == 302
    )
    info = current()
    meal = str(info.meals[0].sysid)
    found = client.post(edit, {"action": "search", "meal_id": meal, "term": "arroz", "revision": info.header.revision})
    assert foods["rice"].ref.encode() in found.content
    assert foods["rice"].ref.encode() not in client.get(edit + "?term=arroz").content  # never by the URL
    chosen = client.post(
        edit, {"action": "choose", "meal_id": meal, "food_ref": foods["rice"].ref, "revision": info.header.revision}
    )
    assert chosen.status_code == 200 and b"Gramas" in chosen.content
    added = client.post(
        edit,
        {
            "action": "add_item",
            "meal_id": meal,
            "food_ref": foods["rice"].ref,
            "quantity": "150",
            "measure": "",
            "revision": info.header.revision,
        },
    )
    assert added.status_code == 302
    info = current()
    item = info.meals[0].items[0]
    # "Recalcular" without script saves the quantities and redirects; with the header it answers the fragment.
    saved = client.post(
        edit, {"action": "recalculate", f"quantity_{item.sysid}": "200", "revision": info.header.revision}
    )
    assert saved.status_code == 302 and current().meals[0].items[0].grams == Decimal("200")
    info = current()
    live = client.post(
        edit,
        {"action": "recalculate", f"quantity_{item.sysid}": "100", "revision": info.header.revision},
        HTTP_X_REQUESTED_WITH="XMLHttpRequest",
    )
    assert live.status_code == 200 and b'id="plan-totals"' in live.content and b"<html" not in live.content
    assert b"128" in live.content and f'data-plan-revision="{info.header.revision + 1}"'.encode() in live.content
    substitutes = reverse("med_nutrition:plan_substitutes", args=(clinic.a.pk, plan_id, item.sysid))
    listed = client.get(substitutes)
    assert listed.status_code == 200 and "Macarrão da casa".encode() in listed.content
    assert client.get(reverse("med_nutrition:plan_source", args=(clinic.a.pk, plan_id))).status_code == 200
    finalize = reverse("med_nutrition:plan_finalize", args=(clinic.a.pk, plan_id))
    assert client.get(finalize).status_code == 200
    done = client.post(finalize, {"revision": current().header.revision})
    assert done.status_code == 302
    view = done["Location"]
    assert client.get(edit).status_code == 302  # a sealed plan is not edited
    command = reverse("med_nutrition:plan_command", args=(clinic.a.pk, plan_id))
    assert client.get(command).status_code == 405
    assert client.post(command, {"action": "issue"}).status_code == 302
    assert "Documento emitido no prontuário".encode() in client.get(view).content
    printed = client.get(view + "?print=1")
    assert printed.status_code == 200 and b"Assinatura e carimbo" in printed.content
    assert client.post(command, {"action": "template", "name": "Almoço leve", "personal": "1"}).status_code == 302
    templates = client.get(reverse("med_nutrition:templates", args=(clinic.a.pk,)))
    assert "Almoço leve".encode() in templates.content
    patient_page = reverse("med_nutrition:patient_section", args=(clinic.a.pk, chart.patient_id))
    assert b"Planos alimentares" in client.get(patient_page).content
    for user in (clinic.a.reception, clinic.a.finance):
        other = Client()
        other.force_login(user)
        assert other.get(view).status_code == 404
        assert other.get(edit).status_code == 404
        assert other.get(new).status_code == 404
