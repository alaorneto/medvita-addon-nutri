"""The pages of the meal plan (#105) without JavaScript, from the new plan to the sheet the patient takes home,
and the services they brought: starting from a plan, swapping a food, delivering and reading a template."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound

from ..models import MealPlan
from ..service_api import (
    AssessmentService,
    PeriodizationService,
    PhaseInput,
    PlanItemInput,
    PlanService,
    TemplateService,
)
from .helpers import clinic_day, save_profile
from .test_plans import plan_setup  # noqa: F401


def _plan(clinic, plan_id):
    with clinic.as_user(clinic.a.nutritionist) as actor:
        return PlanService().plan(actor=actor, plan_id=plan_id)


def _build(clinic, chart, foods, *, key="k", finalize=False, meals=(("Almoço", (("rice", "150"),)),), **values):
    """A plan of the nutritionist with its meals and foods."""
    service = PlanService()
    with clinic.as_user(clinic.a.nutritionist) as actor:
        info = service.draft(actor=actor, chart_id=chart.sysid, idempotency_key=key, **values)
        for label, items in meals:
            info = service.add_meal(
                actor=actor, plan_id=info.header.sysid, label=label, expected_revision=info.header.revision
            )
            for food, quantity in items:
                info = service.add_item(
                    actor=actor,
                    plan_id=info.header.sysid,
                    meal_id=info.meals[-1].sysid,
                    data=PlanItemInput(foods[food].ref, Decimal(quantity)),
                    expected_revision=info.header.revision,
                )
        if finalize:
            info = service.finalize(actor=actor, plan_id=info.header.sysid, expected_revision=info.header.revision)
    return info


@pytest.fixture
def pages(plan_setup):  # noqa: F811
    clinic, chart, foods = plan_setup
    client = Client()
    client.force_login(clinic.a.nutritionist)

    def url(name, *args):
        return reverse(f"med_nutrition:{name}", args=(clinic.a.pk, *args))

    return clinic, chart, foods, client, url


def test_a_plan_from_the_first_page_to_the_sheet(pages):
    clinic, chart, foods, client, url = pages
    new = url("plan_new", chart.sysid)
    page = client.get(new)
    assert page.status_code == 200 and "no-store" in page["Cache-Control"]
    assert page.context["form"]["starts_on"].value() == clinic_day()
    values = {"start": "blank", "kind": "calculated", "targets_from": "typed", "target_kcal": "2000"}
    assert client.post(new, {**values, "target_kcal": "1"}).status_code == 400
    started = client.post(new, {**values, "title": "Reeducação"})
    assert started.status_code == 302
    edit = started["Location"]
    plan_id = edit.rstrip("/").split("/")[-2]

    def post(**data):
        return client.post(edit, {"revision": _plan(clinic, plan_id).header.revision, **data})

    assert post(action="add_meal", label="Almoço", time="12:00").status_code == 302
    meal = str(_plan(clinic, plan_id).meals[0].sysid)
    # The search opens inside the meal; the term comes only by POST.
    assert client.get(f"{edit}?add={meal}").context["editor"].adding is not None
    found = post(action="search", meal_id=meal, term="arroz")
    assert foods["rice"].ref.encode() in found.content
    assert foods["rice"].ref.encode() not in client.get(f"{edit}?add={meal}&term=arroz").content
    chosen = post(choose=foods["pasta"].ref, meal_id=meal)
    form = chosen.context["editor"].item_form
    assert form["measure"].value() == "serving"  # the household measure comes first
    wrong = post(action="add_item", meal_id=meal, food_ref=foods["rice"].ref, quantity="", measure="")
    assert wrong.status_code == 400 and "quantity" in wrong.context["editor"].item_form.errors
    assert post(action="add_item", meal_id=meal, food_ref=foods["rice"].ref, quantity="150").status_code == 302
    # A food the library does not have is registered from the label and enters the meal.
    missing = post(action="search", meal_id=meal, term="Barra inventada")
    assert missing.context["editor"].quick_food is not None
    label = {"new_name": "Barra inventada", "new_serving_grams": "30", "new_servings": "1", "new_energy_kcal": "110"}
    assert post(action="register", meal=meal, **label).status_code == 302
    rice, bar = _plan(clinic, plan_id).meals[0].items
    assert (bar.food_name, round(bar.energy_kcal)) == ("Barra inventada", 110)
    # "Atualizar total" saves the quantities; asked by the script, it answers only the values that change.
    assert post(action="recalculate", **{f"quantity_{rice.sysid}": "200,5"}).status_code == 302
    assert _plan(clinic, plan_id).meals[0].items[0].grams == Decimal("200.5")
    revision = _plan(clinic, plan_id).header.revision
    live = client.post(
        edit,
        {"action": "recalculate", f"quantity_{rice.sysid}": "100", "revision": revision},
        HTTP_X_REQUESTED_WITH="XMLHttpRequest",
    )
    text = live.content.decode()
    assert live.status_code == 200 and "<html" not in text and f'data-plan-revision="{revision + 1}"' in text
    assert f'id="energy-{rice.sysid}" data-live>128 kcal' in text and "238 de 2.000 kcal" in text
    # A stale revision changes nothing.
    client.post(edit, {"action": "remove_item", "item_id": str(bar.sysid), "revision": revision})
    assert len(_plan(clinic, plan_id).meals[0].items) == 2
    refused = post(action="details", title="Reeducação", starts_on="2026-02-10", ends_on="2026-02-01")
    assert refused.status_code == 400 and "ends_on" in refused.context["editor"].details.errors
    note = {"patient_guidance": "Beba água.", "internal_note": "Observar adesão."}
    assert post(action="details", title="Reeducação", starts_on=clinic_day().isoformat(), **note).status_code == 302

    finalize = url("plan_finalize", plan_id)
    page = client.get(finalize)
    assert "passa a Vigente hoje" in page.content.decode()
    assert client.post(finalize, {"revision": 1}).status_code == 302 and not _plan(clinic, plan_id).sealed
    assert client.post(finalize, {"revision": _plan(clinic, plan_id).header.revision}).status_code == 302
    view = url("plan", plan_id)
    assert client.get(edit)["Location"] == view  # a sealed plan is not edited
    text = client.get(view).content.decode()
    assert "ainda não recebeu este plano" in text and "Entregar ao paciente" in text and "Observar adesão" in text
    deliver = url("plan_deliver", plan_id)
    assert client.get(deliver).status_code == 200
    sent = client.post(deliver, {"channel": "portal", "revision": _plan(clinic, plan_id).header.revision})
    assert sent["Location"] == view
    info = _plan(clinic, plan_id)
    assert info.document_id is not None and info.header.delivered_via == "portal"
    text = client.get(view).content.decode()
    assert "Entregue pelo portal em" in text and "ainda não recebeu" not in text
    # What the patient takes home: what to eat and when, and nothing of the technical side.
    sheet = client.get(f"{view}?print=1").content.decode()
    assert "Arroz da casa, 100 g" in sheet and "Beba água." in sheet and "Assinatura e carimbo" in sheet
    article = sheet[sheet.index("<article") : sheet.index("</article>")]
    for technical in ("kcal", "Observar adesão", "Meta", "Proteína", "Tabela", info.seal_digest):
        assert technical not in article, technical
    assert client.get(url("plan_shopping", plan_id)).status_code == 200

    archive = url("plan_archive", plan_id)
    assert "não volta a ser" in client.get(archive).content.decode()
    assert client.post(archive, {"revision": _plan(clinic, plan_id).header.revision}).status_code == 302
    assert _plan(clinic, plan_id).header.status == "archived"

    for user in (clinic.a.reception, clinic.a.finance):
        other = Client()
        other.force_login(user)
        for address in (new, edit, view, finalize, deliver, archive, url("plan_template", plan_id)):
            assert other.get(address).status_code == 404, address


def test_the_new_plan_offers_what_is_known_of_the_patient(pages):
    clinic, chart, foods, client, url = pages
    today = clinic_day()
    old = _build(clinic, chart, foods, title="Base", target_kcal=1900, finalize=True)
    with clinic.as_user(clinic.a.nutritionist) as actor:
        AssessmentService().start(actor=actor, chart_id=chart.sysid, idempotency_key="draft")
        cycle = PeriodizationService().create(actor=actor, chart_id=chart.sysid, title="Ciclo", idempotency_key="c")
        for label, first, last, kcal in (("Base", 0, 20, 2100), ("Prova", 21, 40, 2300)):
            cycle = PeriodizationService().add_phase(
                actor=actor,
                periodization_id=cycle.sysid,
                data=PhaseInput(
                    label=label,
                    kind="preparation",
                    starts_on=today + timedelta(days=first),
                    ends_on=today + timedelta(days=last),
                    target_kcal=kcal,
                ),
                expected_revision=cycle.revision,
            )
    new = url("plan_new", chart.sysid)
    page = client.get(new)
    text = page.content.decode()
    form = page.context["form"]
    assert form["start"].value() == "last" and form["targets_from"].value() == f"phase:{cycle.phases[0].sysid}"
    assert "Da fase Base: 2.100 kcal" in text and "Da fase Prova: 2.300 kcal" in text
    assert "Do plano" in text and "1.900 kcal" in text and "avaliação em rascunho" in text
    asked = client.get(f"{new}?phase={cycle.phases[1].sysid}").context["form"]
    assert asked["starts_on"].value() == today + timedelta(days=21) and asked["title"].value() == "Prova"
    made = client.post(new, {"start": "last", "targets_from": f"phase:{cycle.phases[1].sysid}"})
    info = _plan(clinic, made["Location"].rstrip("/").split("/")[-2])
    # The foods come from the last plan; the targets are the phase's and the dates are new.
    assert [item.food_name for meal in info.meals for item in meal.items] == ["Arroz da casa"]
    assert info.target_kcal == 2300 and info.header.starts_on is None and info.header.supersedes_id is None
    assert _plan(clinic, old.header.sysid).header.status == "final"
    # A choice that was not offered is refused by the form.
    assert client.post(new, {"start": "last", "targets_from": f"energy:{chart.sysid}"}).status_code == 400


def test_draft_from_a_plan_takes_the_foods_and_nothing_else(plan_setup):  # noqa: F811
    clinic, chart, foods = plan_setup
    old = _build(clinic, chart, foods, title="Base", target_kcal=1900, finalize=True)
    open_draft = _build(clinic, chart, foods, key="open")
    service = PlanService()
    with clinic.as_user(clinic.a.nutritionist) as actor:
        info = service.draft(
            actor=actor, chart_id=chart.sysid, from_plan_id=old.header.sysid, title="Novo", idempotency_key="n"
        )
        assert [meal.label for meal in info.meals] == ["Almoço"] and info.target_kcal is None
        assert info.header.supersedes_id is None
        with pytest.raises(Conflict) as refused:
            service.draft(actor=actor, chart_id=chart.sysid, from_plan_id=open_draft.header.sysid, idempotency_key="x")
        assert refused.value.code == "draft"
        assert service.use(actor=actor, plan_id=old.header.sysid).state == "current"
    with clinic.as_user(clinic.a.reception) as actor, pytest.raises((NotFound, Forbidden)):
        service.draft(actor=actor, chart_id=chart.sysid, from_plan_id=old.header.sysid, idempotency_key="r")
    with clinic.as_user(clinic.b.nutritionist, clinic.org_b) as actor, pytest.raises(NotFound):
        service.use(actor=actor, plan_id=old.header.sysid)


def test_swapping_a_food_and_undoing_it(pages):
    clinic, chart, foods, client, url = pages
    info = _build(clinic, chart, foods, meals=(("Almoço", (("rice", "150"), ("milk", "200"))),))
    plan_id, item = info.header.sysid, info.meals[0].items[0]
    swap = url("plan_swap", plan_id, item.sysid)
    page = client.get(swap)
    (suggested,) = page.context["suggested"]
    assert suggested["option"].ref == foods["pasta"].ref and "Usar no lugar" in page.content.decode()
    found = client.post(swap, {"action": "search", "term": "leite"})
    assert [row["option"].ref for row in found.context["found"]] == [foods["milk"].ref]
    option = suggested["option"]
    values = {"food_ref": option.ref, "quantity": str(option.quantity), "measure": option.measure_key}
    done = client.post(swap, {**values, "revision": info.header.revision}, follow=True)
    assert "Desfazer" in done.content.decode()
    fresh = _plan(clinic, plan_id)
    assert [row.food_name for row in fresh.meals[0].items] == ["Macarrão da casa", "Leite integral da casa"]
    # Two swaps on the same revision: one winner.
    client.post(swap, {**values, "food_ref": foods["rice"].ref, "quantity": "10", "revision": info.header.revision})
    assert _plan(clinic, plan_id).header.revision == fresh.header.revision
    undo = {"food_ref": item.food_ref, "quantity": "150,000", "measure": "", "revision": fresh.header.revision}
    assert client.post(swap, undo).status_code == 302
    assert _plan(clinic, plan_id).meals[0].items[0].food_name == "Arroz da casa"
    service = PlanService()
    revision = _plan(clinic, plan_id).header.revision
    with clinic.as_user(clinic.a.nutritionist) as actor, pytest.raises(InvalidInput):
        service.replace_item(
            actor=actor,
            plan_id=plan_id,
            item_id=item.sysid,
            data=PlanItemInput(item.food_ref, Decimal(10)),
            expected_revision=revision,
        )
    data = PlanItemInput(foods["pasta"].ref, Decimal(10))
    for user, organization, refused in (
        (clinic.a.nutrologist, None, Forbidden),
        (clinic.a.reception, None, NotFound),
        (clinic.b.nutritionist, clinic.org_b, NotFound),
    ):
        context = clinic.as_user(user, organization) if organization else clinic.as_user(user)
        with context as actor, pytest.raises(refused):
            service.replace_item(
                actor=actor, plan_id=plan_id, item_id=item.sysid, data=data, expected_revision=revision
            )


def test_options_and_alerts_of_what_the_patient_avoids(pages):
    clinic, chart, foods, client, url = pages
    save_profile(clinic, clinic.a, clinic.a.nutritionist, chart.sysid, restrictions=(), intolerances="Lactose")
    info = _build(clinic, chart, foods, meals=(("Lanche", (("milk", "200"), ("rice", "150"))),))
    plan_id = info.header.sysid
    milk, rice = info.meals[0].items
    with clinic.as_user(clinic.a.nutritionist) as actor:
        (alert,) = PlanService().alerts(actor=actor, plan_id=plan_id)
        assert (alert.kind, alert.item_id, alert.serious) == ("intolerance", milk.sysid, False)
    text = client.get(url("plan_edit", plan_id)).content.decode()
    assert "1 alimento tem intolerância registrada" in text and "Trocar alimento" in text
    options = url("plan_substitutes", plan_id, rice.sysid)
    (row,) = client.get(options).context["options"]
    values = {"food_ref": row["option"].ref, "quantity": str(row["option"].quantity), "basis": "group"}
    values["measure"] = row["option"].measure_key
    assert client.post(options, {**values, "action": "add", "revision": info.header.revision}).status_code == 302
    page = client.get(options)
    (kept,) = page.context["chosen"]
    assert kept["sub"].food_name == "Macarrão da casa" and page.context["options"] == []
    assert "ou Macarrão da casa, 4 Escumadeira" in client.get(url("plan_edit", plan_id)).content.decode().replace(
        "\n", " "
    )
    revision = _plan(clinic, plan_id).header.revision
    removed = {"action": "remove", "substitute_id": str(kept["sub"].sysid), "revision": revision}
    assert client.post(options, removed).status_code == 302 and client.get(options).context["chosen"] == []


def test_delivery_asks_for_the_allergy_and_records_the_paper(pages):
    from applications.med_records.service_api import RecordsService

    clinic, chart, foods, client, url = pages
    info = _build(clinic, chart, foods, meals=(("Lanche", (("milk", "200"),)),), finalize=True)
    plan_id = info.header.sysid
    service = PlanService()
    with clinic.as_user(clinic.a.nutritionist) as actor:
        RecordsService().add_allergy(
            actor=actor, chart_id=chart.sysid, substance="Leite", severity="severe", idempotency_key="al"
        )
    deliver = url("plan_deliver", plan_id)
    asked = client.post(deliver, {"channel": "portal", "revision": info.header.revision})
    assert asked.status_code == 400 and "confirm_allergies" in asked.context["form"].errors
    assert _plan(clinic, plan_id).header.delivered_at is None
    confirmed = {"channel": "portal", "confirm_allergies": "on", "revision": info.header.revision}
    assert client.post(deliver, confirmed).status_code == 302
    delivered = _plan(clinic, plan_id)
    assert delivered.document_id is not None and delivered.seal_digest == info.seal_digest
    printed = client.post(deliver, {"channel": "print", "revision": delivered.header.revision})
    assert printed["Location"].endswith("?print=1") and _plan(clinic, plan_id).header.delivered_via == "portal"
    # The sheet printed later is no other delivery: the plan stays in the portal, as it was recorded.
    assert _plan(clinic, plan_id).header == delivered.header
    revision = _plan(clinic, plan_id).header.revision
    with clinic.as_user(clinic.a.nutritionist) as actor:
        with pytest.raises(Conflict) as stale:
            service.deliver(actor=actor, plan_id=plan_id, channel="print", expected_revision=revision - 1)
        assert stale.value.code == "stale_revision"
        with pytest.raises(InvalidInput):
            service.deliver(actor=actor, plan_id=plan_id, channel="fax", expected_revision=revision)
    draft = _build(clinic, chart, foods, key="draft")
    with clinic.as_user(clinic.a.nutritionist) as actor, pytest.raises(Conflict):
        service.deliver(
            actor=actor, plan_id=draft.header.sysid, channel="print", expected_revision=draft.header.revision
        )
    with clinic.as_user(clinic.b.nutritionist, clinic.org_b) as actor, pytest.raises(NotFound):
        service.deliver(actor=actor, plan_id=plan_id, channel="print", expected_revision=revision)
    with clinic.as_user(clinic.a.reception) as actor, pytest.raises(NotFound):
        service.deliver(actor=actor, plan_id=plan_id, channel="print", expected_revision=revision)


def test_a_corrected_plan_replaces_the_document_and_the_plan_in_force(pages):
    clinic, chart, foods, client, url = pages
    first = _build(clinic, chart, foods, title="Base", starts_on=clinic_day(), finalize=True)
    client.post(url("plan_deliver", first.header.sysid), {"channel": "portal", "revision": first.header.revision})
    corrected = client.post(url("plan_command", first.header.sysid), {"action": "copy"})
    second = corrected["Location"].rstrip("/").split("/")[-2]
    text = client.get(url("plan_finalize", second)).content.decode()
    assert f"O {first.header.code} passa a Substituído." in text
    client.post(url("plan_finalize", second), {"revision": _plan(clinic, second).header.revision})
    text = client.get(url("plan", first.header.sysid)).content.decode()
    assert "entrou no lugar deste plano" in text and "Abrir o plano novo" in text and "Entregar ao paciente" not in text
    client.post(url("plan_deliver", second), {"channel": "portal", "revision": _plan(clinic, second).header.revision})
    text = client.get(url("plan", first.header.sysid)).content.decode()
    assert "Substituído pelo" in text  # the document of the chart, too


@pytest.mark.usefixtures("steady_appearance")
def test_templates_show_what_they_bring_without_a_query_for_each(pages):
    clinic, chart, foods, client, url = pages
    info = _build(clinic, chart, foods, meals=(("Almoço", (("rice", "150"), ("milk", "200"))),))
    save = url("plan_template", info.header.sysid)
    assert client.post(save, {"name": "", "owner": "clinic"}).status_code == 400
    assert client.post(save, {"name": "Almoço leve", "tags": "leve, dia", "owner": "clinic"}).status_code == 302
    listing = url("templates")
    text = client.get(listing).content.decode()
    assert "Almoço leve" in text and "314 kcal" in text and "Da clínica" in text

    def statements():
        with CaptureQueriesContext(connection) as captured:
            assert client.get(listing).status_code == 200
        return len(captured)

    statements()
    one = statements()
    for number in range(4):
        client.post(save, {"name": f"Modelo {number}", "owner": "me"})
    client.get(listing)  # the messages of the saves are read here
    assert statements() == one
    with clinic.as_user(clinic.a.nutritionist) as actor:
        details = TemplateService().details(actor=actor)
        assert len(details) == 5
        found = next(item for item in details if item.info.name == "Almoço leve")
        personal = next(item for item in details if item.info.personal)
    assert [food.name for food in found.meals[0].foods] == ["Arroz da casa", "Leite integral da casa"]
    edit = url("template_edit", found.info.sysid)
    page = client.get(edit)
    assert "Arroz da casa, 150 g" in page.content.decode() and "1 refeição" in page.content.decode()
    stale = client.post(edit, {"name": "Outro", "is_active": "on", "revision": found.info.revision + 5})
    assert stale.status_code == 400
    saved = client.post(edit, {"name": "Leve", "tags": "", "revision": found.info.revision})
    assert saved.status_code == 302 and "Fora de uso" in client.get(listing).content.decode()
    with clinic.as_user(clinic.a.nutrologist) as actor, pytest.raises(NotFound):
        TemplateService().template(actor=actor, template_id=personal.info.sysid)
    with clinic.as_user(clinic.b.nutritionist, clinic.org_b) as actor, pytest.raises(NotFound):
        TemplateService().template(actor=actor, template_id=found.info.sysid)
    reception = Client()
    reception.force_login(clinic.a.reception)
    assert reception.get(edit).status_code == 404


@pytest.mark.usefixtures("steady_appearance")
def test_the_editor_reads_the_same_for_two_foods_and_for_ten(pages):
    clinic, chart, foods, client, url = pages
    small = _build(clinic, chart, foods, key="small", meals=(("Almoço", (("rice", "10"), ("milk", "10"))),))
    many = (("Almoço", (("rice", "10"),) * 5), ("Jantar", (("milk", "10"),) * 5))
    large = _build(clinic, chart, foods, key="large", meals=many)

    def statements(name, info):
        address = url(name, info.header.sysid)
        client.get(address)
        with CaptureQueriesContext(connection) as captured:
            assert client.get(address).status_code == 200
        return len(captured)

    for name in ("plan_edit", "plan_finalize", "plan"):
        assert statements(name, small) == statements(name, large), name


def test_delivery_is_outside_the_seal(plan_setup):  # noqa: F811
    assert not {"delivered_at", "delivered_via"} & set(MealPlan.seal_fields)
