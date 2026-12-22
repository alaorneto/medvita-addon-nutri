"""Dietary surveys: photographed items, daily totals, the frequency questionnaire, the seal and the DRI."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest

from applications.med_foods.service_api import CustomFoodInput, FoodService
from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound
from skeleton.testing.service_api import assert_service_contract

from ..service_api import PregnancyInput, PregnancyService, SurveyItemInput, SurveyService
from .helpers import clinic_day, patient_with_chart, setup_workspace

RICE = (("energy_kcal", Decimal("128")), ("protein_g", Decimal("2.5")), ("iron_mg", Decimal("0.1")))
JUICE = (("energy_kcal", Decimal("40")),)  # no protein: the protein total becomes incomplete


def service():
    return SurveyService()


@pytest.fixture
def survey_setup(clinic):
    setup_workspace(clinic)
    with clinic.as_user(clinic.a.admin) as admin:
        FoodService().setup(
            actor=admin, member_group_ids=(clinic.a.groups["professionals"],), idempotency_key="library"
        )
    patient, chart = patient_with_chart(clinic, birth_date=date(1990, 6, 1), sex="female")
    with clinic.as_user(clinic.a.nutritionist) as actor:
        foods = FoodService()
        rice = foods.create_custom_food(
            actor=actor,
            data=CustomFoodInput(
                name="Arroz da casa", nutrients=RICE, serving_grams=Decimal("150"), serving_label="Escumadeira"
            ),
        )
        juice = foods.create_custom_food(actor=actor, data=CustomFoodInput(name="Suco da casa", nutrients=JUICE))
    return clinic, chart, rice, juice


def test_service_contract():
    assert_service_contract(SurveyService)


def test_rn05_totals_come_from_the_photographs(survey_setup):
    clinic, chart, rice, juice = survey_setup
    with clinic.as_user(clinic.a.nutritionist) as actor:
        draft = service().start(actor=actor, chart_id=chart.sysid, kind="recall_24h", idempotency_key="s1")
        assert draft.header.code.startswith("I") and draft.life_stage == "" and draft.sex == "female"
        info = service().add_item(
            actor=actor,
            survey_id=draft.header.sysid,
            data=SurveyItemInput(rice.ref, Decimal("2"), measure="serving", meal="Almoço"),
            expected_revision=draft.header.revision,
        )
        item = info.items[0]
        assert (item.food_name, item.measure_label, item.grams) == ("Arroz da casa", "Escumadeira", Decimal("300"))
        assert dict(info.totals)["energy_kcal"] == Decimal("384") and "protein_g" not in info.incomplete
        # A new version of the food changes nothing already photographed.
        FoodService().update_custom_food(
            actor=actor,
            food_id=rice.sysid,
            data=CustomFoodInput(name="Arroz novo", nutrients=(("energy_kcal", Decimal("200")),)),
            expected_revision=rice.revision,
        )
        info = service().add_item(
            actor=actor,
            survey_id=draft.header.sysid,
            data=SurveyItemInput(juice.ref, Decimal("200"), meal="Almoço"),
            expected_revision=info.header.revision,
        )
        totals = dict(info.totals)
        assert totals["energy_kcal"] == Decimal("464") and info.items[0].food_name == "Arroz da casa"
        assert "protein_g" in info.incomplete and totals["protein_g"] == Decimal("7.5")
        updated = service().update_item(
            actor=actor,
            survey_id=draft.header.sysid,
            item_id=info.items[1].sysid,
            data=SurveyItemInput(juice.ref, Decimal("100")),
            expected_revision=info.header.revision,
        )
        assert dict(updated.totals)["energy_kcal"] == Decimal("424")
        with pytest.raises(InvalidInput) as other_food:
            service().update_item(
                actor=actor,
                survey_id=draft.header.sysid,
                item_id=info.items[1].sysid,
                data=SurveyItemInput(rice.ref, Decimal("100")),
                expected_revision=updated.header.revision,
            )
        assert "food_ref" in other_food.value.errors
        with pytest.raises(Conflict):
            service().remove_item(
                actor=actor,
                survey_id=draft.header.sysid,
                item_id=info.items[1].sysid,
                expected_revision=info.header.revision,
            )
        removed = service().remove_item(
            actor=actor,
            survey_id=draft.header.sysid,
            item_id=info.items[1].sysid,
            expected_revision=updated.header.revision,
        )
        assert len(removed.items) == 1 and "protein_g" not in removed.incomplete


def test_ffq_daily_means_and_frequency_only_there(survey_setup):
    clinic, chart, rice, _juice = survey_setup
    with clinic.as_user(clinic.a.nutritionist) as actor:
        ffq = service().start(actor=actor, chart_id=chart.sysid, kind="ffq", idempotency_key="f1")
        info = service().add_item(
            actor=actor,
            survey_id=ffq.header.sysid,
            data=SurveyItemInput(rice.ref, Decimal("100"), times=3, period="week"),
            expected_revision=ffq.header.revision,
        )
        assert info.items[0].daily_grams == Decimal(300) / 7
        recall = service().start(actor=actor, chart_id=chart.sysid, kind="recall_24h", idempotency_key="r1")
        with pytest.raises(InvalidInput) as refused:
            service().add_item(
                actor=actor,
                survey_id=recall.header.sysid,
                data=SurveyItemInput(rice.ref, Decimal("100"), times=3, period="week"),
                expected_revision=recall.header.revision,
            )
        assert "times" in refused.value.errors
        for data, field in (
            (SurveyItemInput(rice.ref, Decimal("0")), "quantity"),
            (SurveyItemInput(rice.ref, Decimal("1"), measure="00000000-0000-0000-0000-000000000000"), "measure"),
            (SurveyItemInput("c:00000000-0000-0000-0000-000000000000", Decimal("1")), "food_ref"),
        ):
            with pytest.raises(InvalidInput) as invalid:
                service().add_item(
                    actor=actor, survey_id=recall.header.sysid, data=data, expected_revision=recall.header.revision
                )
            assert field in invalid.value.errors
        with pytest.raises(InvalidInput):
            service().start(actor=actor, chart_id=chart.sysid, kind="diary", idempotency_key="x")


def test_finalize_seals_the_survey_and_its_items(survey_setup):
    from django.db import DatabaseError, connection, transaction

    clinic, chart, rice, _juice = survey_setup
    with clinic.as_user(clinic.a.nutritionist) as actor:
        draft = service().start(actor=actor, chart_id=chart.sysid, kind="habitual_day", idempotency_key="h1")
        with pytest.raises(Conflict) as empty:
            service().finalize(actor=actor, survey_id=draft.header.sysid, expected_revision=draft.header.revision)
        assert empty.value.code == "empty"
        info = service().add_item(
            actor=actor,
            survey_id=draft.header.sysid,
            data=SurveyItemInput(rice.ref, Decimal("150")),
            expected_revision=draft.header.revision,
        )
        final = service().finalize(
            actor=actor,
            survey_id=draft.header.sysid,
            note="Come pouco à noite.",
            expected_revision=info.header.revision,
        )
        assert final.sealed and final.seal_digest and final.header.status == "final" and not final.writable
        with pytest.raises(Conflict) as sealed:
            service().add_item(
                actor=actor,
                survey_id=draft.header.sysid,
                data=SurveyItemInput(rice.ref, Decimal("10")),
                expected_revision=final.header.revision,
            )
        assert sealed.value.code == "final"
        for statement in (
            "UPDATE med_nutrition_dietarysurvey SET note = 'x' WHERE sysid = %s",
            "UPDATE med_nutrition_dietarysurveyitem SET quantity = 1 WHERE survey_id = %s",
        ):
            with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
                cursor.execute(statement, [str(draft.header.sysid)])


def test_conjunction_and_only_the_author_writes(survey_setup):
    clinic, chart, rice, _juice = survey_setup
    with clinic.as_user(clinic.a.nutritionist) as actor:
        draft = service().start(actor=actor, chart_id=chart.sysid, kind="recall_24h", idempotency_key="s1")
        assert [item.sysid for item in service().surveys(actor=actor, chart_id=chart.sysid)] == [draft.header.sysid]
    with clinic.as_user(clinic.a.nutrologist) as actor:
        assert service().survey(actor=actor, survey_id=draft.header.sysid).writable is False
        with pytest.raises(Forbidden):
            service().add_item(
                actor=actor,
                survey_id=draft.header.sysid,
                data=SurveyItemInput(rice.ref, Decimal("10")),
                expected_revision=draft.header.revision,
            )
    for user in (clinic.a.reception, clinic.a.finance):
        with clinic.as_user(user) as actor:
            with pytest.raises(NotFound):
                service().survey(actor=actor, survey_id=draft.header.sysid)
            with pytest.raises(NotFound):
                service().adequacy(actor=actor, survey_id=draft.header.sysid)
    with clinic.as_user(clinic.b.nutritionist, clinic.b.organization) as actor, pytest.raises(NotFound):
        service().survey(actor=actor, survey_id=draft.header.sysid)


def test_adequacy_follows_the_photographed_life_stage(survey_setup):
    clinic, chart, rice, _juice = survey_setup
    with clinic.as_user(clinic.a.nutritionist) as actor:
        plain = service().start(actor=actor, chart_id=chart.sysid, kind="recall_24h", idempotency_key="p0")
        lactating = service().start(
            actor=actor, chart_id=chart.sysid, kind="recall_24h", lactating=True, idempotency_key="l1"
        )
        PregnancyService().start(
            actor=actor,
            chart_id=chart.sysid,
            data=PregnancyInput(Decimal("60"), Decimal("165"), lmp_date=clinic_day() - timedelta(weeks=20)),
            idempotency_key="g1",
        )
        pregnant = service().start(actor=actor, chart_id=chart.sysid, kind="recall_24h", idempotency_key="p1")
        with pytest.raises(InvalidInput):
            service().start(actor=actor, chart_id=chart.sysid, kind="recall_24h", lactating=True, idempotency_key="p2")
        assert (plain.life_stage, lactating.life_stage, pregnant.life_stage) == ("", "lactation", "pregnancy")
        rdas = {}
        for draft in (plain, pregnant):
            info = service().add_item(
                actor=actor,
                survey_id=draft.header.sysid,
                data=SurveyItemInput(rice.ref, Decimal("300")),
                expected_revision=draft.header.revision,
            )
            found = {item.nutrient: item for item in service().adequacy(actor=actor, survey_id=info.header.sysid)}
            rdas[draft.life_stage] = found["iron_mg"].rda
            assert found["iron_mg"].intake == Decimal("0.3") and found["iron_mg"].status == "inadequate"
            assert found["calcium_mg"].intake is None and found["calcium_mg"].status == "incomplete"
            assert not found["iron_mg"].checked
        assert rdas == {"": Decimal(18), "pregnancy": Decimal(27)}


def test_pages_register_a_recall_without_script(survey_setup):
    from django.test import Client
    from django.urls import reverse

    clinic, chart, rice, _juice = survey_setup
    client = Client()
    client.force_login(clinic.a.nutritionist)
    new = reverse("med_nutrition:survey_new", args=(clinic.a.pk, chart.sysid))
    # The old form's address goes back to the tab; the button opens the draft at once, on yesterday.
    assert client.get(new)["Location"].endswith(f"/patients/{chart.patient_id}/")
    started = client.post(new)
    assert started.status_code == 302
    edit = started["Location"]
    page = client.get(edit)
    assert page.status_code == 200 and "no-store" in page["Cache-Control"]
    revision = 1
    found = client.post(edit, {"action": "search", "term": "arroz", "revision": revision})
    assert found.status_code == 200 and rice.ref.encode() in found.content
    assert b'method="post"' in found.content and b"arroz" not in edit.encode()
    chosen = client.post(edit, {"action": "choose", "food_ref": rice.ref, "revision": revision})
    assert chosen.status_code == 200 and b"Escumadeira" in chosen.content
    added = client.post(
        edit,
        {
            "action": "add",
            "food_ref": rice.ref,
            "quantity": "1,5",
            "measure": "serving",
            "meal": "Almoço",
            "revision": revision,
        },
    )
    assert added.status_code == 302
    listing = client.get(edit)
    assert b"Arroz da casa" in listing.content and b"288" in listing.content  # 225 g × 128 kcal/100 g
    survey_id = edit.rstrip("/").split("/")[-2]
    finalize = reverse("med_nutrition:survey_finalize", args=(clinic.a.pk, survey_id))
    assert client.get(finalize).status_code == 200
    done = client.post(finalize, {"revision": 2, "note": ""})
    assert done.status_code == 302
    read = client.get(done["Location"])
    assert read.status_code == 200 and "Comparação com a DRI".encode() in read.content
    assert "Provável inadequação".encode() in read.content
    assert client.get(edit).status_code == 302  # a sealed survey is not edited
    # A GET with the term in the query string never searches.
    assert rice.ref.encode() not in client.get(edit + "?term=arroz").content
    patient_page = reverse("med_nutrition:patient_section", args=(clinic.a.pk, chart.patient_id))
    assert "Inquéritos alimentares".encode() in client.get(patient_page).content
    for user in (clinic.a.reception, clinic.a.finance):
        other = Client()
        other.force_login(user)
        assert other.get(done["Location"]).status_code == 404
        assert other.get(new).status_code == 404 and other.post(new).status_code == 404
