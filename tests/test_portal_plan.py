"""The meal plan in the patient portal (#105, medvita-business#227): who reads which plan, what is never shown,
the shopping list, the PDF and the cards of the portal's home.

The portal's app is not installed here: ``nutri_reference`` admits the person and links the patients through
``register_portal_patients``, and offers a slot of the same shape as ``med_portal.home_links``.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from applications.med_foods.service_api import FoodService, RecipeInput
from applications.med_nutrition.service_api import PlanItemInput, PlanService
from applications.med_nutrition.tests.helpers import clinic_day, patient_with_chart
from applications.med_nutrition.tests.test_plan_pages import _build
from applications.med_nutrition.tests.test_plans import plan_setup  # noqa: F401
from applications.med_patients.service_api import PatientService
from applications.nutri_reference.apps import PORTAL_LINKS
from skeleton.service_api import Forbidden, InvalidInput, NotFound
from skeleton.service_api.external import ExternalAccessService
from skeleton.testing.external import (
    ExternalScenario,
    acting_external,
    assert_external_contract,
    enable_portal,
    grant_external_access,
)
from tests.support import _identity

ALL = ("act", "appointments", "documents", "receipts")  # the patient's and the legal representative's link


def _person(name: str):
    from skeleton.tenancy.context import system_context

    with system_context(reason="fixture:portal-identity"):
        return _identity(f"{name}@portal.example.test")


def link(user, organization, *patients):
    """The link the portal's app keeps: a patient's ``sysid``, or ``(sysid, scopes)`` for a companion."""
    with acting_external(user, organization) as actor:
        PORTAL_LINKS[ExternalAccessService().me(actor=actor).sysid] = patients


def deliver(clinic, info, channel="portal"):
    with clinic.as_user(clinic.a.nutritionist) as actor:
        return PlanService().deliver(
            actor=actor,
            plan_id=info.header.sysid,
            channel=channel,
            confirm_allergies=True,
            expected_revision=info.header.revision,
        )


class Portal:
    """The clinic, its patient's chart and foods, and an external person of the organization A."""

    def __init__(self, clinic, chart, foods):
        self.clinic, self.chart, self.foods = clinic, chart, foods
        for organization in (clinic.org_a, clinic.org_b):
            enable_portal(organization)
        self.person = _person("patient")
        grant_external_access(clinic.org_a, self.person, app_label="nutri_reference")
        link(self.person, clinic.org_a, chart.patient_id)
        self.client = Client()
        self.client.force_login(self.person)

    def another(self, name, *patients):
        """Another external person of A, linked to ``patients``."""
        user = _person(name)
        grant_external_access(self.clinic.org_a, user, app_label="nutri_reference")
        link(user, self.clinic.org_a, *patients)
        return user

    def url(self, name, *args):
        return reverse(f"med_nutrition_portal:{name}", args=(self.clinic.a.pk, *args))

    def build(self, chart=None, *, key="k", **values):
        values.setdefault("starts_on", clinic_day())
        values.setdefault("finalize", True)
        return _build(self.clinic, chart or self.chart, self.foods, key=key, **values)

    def plans(self, user=None):
        with acting_external(user or self.person, self.clinic.org_a) as actor:
            return PlanService().portal_plans(actor=actor)

    def closed(self, plan_id, user=None):
        """Every way to one plan answers the same not found, and the index does not say why."""
        user = user or self.person
        service = PlanService()
        with acting_external(user, self.clinic.org_a) as actor:
            assert plan_id not in {item.sysid for item in service.portal_plans(actor=actor)}
            for method in (service.portal_plan, service.portal_shopping, service.portal_plan_pdf_url):
                with pytest.raises(NotFound):
                    method(actor=actor, plan_id=plan_id)
        client = Client()
        client.force_login(user)
        for name in ("plan_of", "shopping_of", "plan_pdf"):
            assert client.get(self.url(name, plan_id)).status_code == 404
        return True


@pytest.fixture
def portal(plan_setup):  # noqa: F811
    PORTAL_LINKS.clear()
    yield Portal(*plan_setup)
    PORTAL_LINKS.clear()


def _full_plan(portal, **values):
    """A plan with everything the patient may and may not see."""
    clinic, foods, service = portal.clinic, portal.foods, PlanService()
    info = portal.build(
        finalize=False,
        title="Titulo reservado",
        target_kcal=1987,
        ends_on=clinic_day() + timedelta(days=20),
        meals=(("Café da manhã", (("milk", "200"),)), ("Almoço", (("rice", "150"),))),
        **values,
    )
    with clinic.as_user(clinic.a.nutritionist) as actor:
        info = service.add_item(
            actor=actor,
            plan_id=info.header.sysid,
            meal_id=info.meals[-1].sysid,
            data=PlanItemInput(foods["pasta"].ref, Decimal("2"), measure="serving"),
            expected_revision=info.header.revision,
        )
        rice = info.meals[-1].items[0].sysid
        info = service.add_substitute(
            actor=actor,
            plan_id=info.header.sysid,
            item_id=rice,
            data=PlanItemInput(foods["pasta"].ref, Decimal("180")),
            basis="group",
            expected_revision=info.header.revision,
        )
        info = service.set_details(
            actor=actor,
            plan_id=info.header.sysid,
            title="Titulo reservado",
            starts_on=info.header.starts_on,
            ends_on=info.header.ends_on,
            internal_note="Nota reservada",
            patient_guidance="Beba água ao longo do dia.\nUse <pouco> sal.",
            expected_revision=info.header.revision,
        )
        return service.finalize(actor=actor, plan_id=info.header.sysid, expected_revision=info.header.revision)


def test_the_patient_reads_the_meals_the_swaps_and_the_guidance_and_nothing_else(portal):
    info = _full_plan(portal)
    delivered = deliver(portal.clinic, info)
    page = portal.client.get(portal.url("plan"))
    text = page.content.decode()
    assert page.status_code == 200 and "no-store" in page["Cache-Control"]
    assert "Meu plano alimentar" in text and "Café da manhã" in text and "Leite integral da casa, 200 g" in text
    assert "Arroz da casa, 150 g" in text and "ou Macarrão da casa" in text and "2 Escumadeira (90 g)" in text
    assert "Beba água ao longo do dia." in text and "Use &lt;pouco&gt; sal." in text and "vale até" in text
    assert "Nut. Bia" in text  # who wrote it, kept at the delivery: the person does not read the agenda's people
    sheet = portal.client.get(portal.url("shopping")).content.decode()
    hidden = ("kcal", "1987", "Nota reservada", "Titulo reservado", "macro", "Energia", "Proteína")
    hidden += (delivered.seal_digest, delivered.header.code, "Paciente de Teste")
    for content in (text, sheet):
        assert not [word for word in hidden if word.lower() in content.lower()]
    with acting_external(portal.person, portal.clinic.org_a) as actor:
        answer = PlanService().portal_plan(actor=actor, plan_id=info.header.sysid)
    assert not [word for word in hidden[:-1] if word.lower() in repr(answer).lower()]


def test_every_page_ends_with_how_to_reach_the_clinic(portal):
    from applications.med_scheduling.service_api import SchedulingService

    with portal.clinic.as_user(portal.clinic.a.admin) as actor:
        practice = SchedulingService().practice(actor=actor)
        SchedulingService().update_practice(
            actor=actor, changes=(("phone", "(61) 3333-0000"),), expected_revision=practice.revision
        )
    addresses = [portal.url("plan"), portal.url("shopping")]
    empty = [portal.client.get(url).content.decode() for url in addresses]
    deliver(portal.clinic, portal.build())
    for text in empty + [portal.client.get(url).content.decode() for url in addresses]:
        assert "Falar com a clínica" in text and 'href="tel:6133330000"' in text


def test_only_the_plan_in_force_delivered_by_the_portal_opens(portal):
    clinic, chart = portal.clinic, portal.chart
    draft = portal.build(key="draft", finalize=False)
    assert portal.closed(draft.header.sysid)
    final = portal.build(key="final")
    assert portal.closed(final.header.sysid)  # not delivered
    printed = deliver(clinic, final, "print")
    assert portal.closed(final.header.sysid)  # only on paper
    delivered = deliver(clinic, printed)
    assert [item.sysid for item in portal.plans()] == [final.header.sysid]
    # Paper after the portal takes nothing away.
    deliver(clinic, delivered, "print")
    assert portal.client.get(portal.url("plan_of", final.header.sysid)).status_code == 200
    # A newer plan leaves the older one out at once, before the newer one is delivered.
    newer = portal.build(key="newer")
    assert portal.closed(final.header.sysid) and portal.plans() == ()
    newer = deliver(clinic, newer)
    assert [item.sysid for item in portal.plans()] == [newer.header.sysid]
    with clinic.as_user(clinic.a.nutritionist) as actor:
        PlanService().archive(actor=actor, plan_id=newer.header.sysid, expected_revision=newer.header.revision)
    # The clinic's list then says the older one is in force again, and the patient reads the same.
    assert portal.closed(newer.header.sysid) and [item.sysid for item in portal.plans()] == [final.header.sysid]
    with clinic.as_user(clinic.a.nutritionist) as actor:
        older = PlanService().plan(actor=actor, plan_id=final.header.sysid)
        PlanService().archive(actor=actor, plan_id=older.header.sysid, expected_revision=older.header.revision)
    assert portal.closed(final.header.sysid) and portal.closed(uuid4())
    empty = portal.client.get(portal.url("plan"))
    assert empty.status_code == 200 and "Nenhum plano alimentar no momento" in empty.content.decode()
    assert "Nenhuma lista de compras" in portal.client.get(portal.url("shopping")).content.decode()
    ended = portal.build(
        key="ended", starts_on=clinic_day() - timedelta(days=40), ends_on=clinic_day() - timedelta(days=5)
    )
    later = portal.build(key="later", starts_on=clinic_day() + timedelta(days=5))
    for info in (ended, later):
        deliver(clinic, info)
        assert portal.closed(info.header.sysid)
    assert chart.patient_id is not None


def test_who_reads_the_plan_is_the_link_with_the_documents(portal):
    clinic, chart = portal.clinic, portal.chart
    plan_id = deliver(clinic, portal.build()).header.sysid
    representative = portal.another("mother", (chart.patient_id, ALL))
    helper = portal.another("helper", (chart.patient_id, ("documents",)))
    for user in (representative, helper):
        assert [item.sysid for item in portal.plans(user)] == [plan_id]
        # One patient to read, no name on the page: there is no one to tell apart.
        assert portal.plans(user)[0].patient_name == ""
    driver = portal.another("driver", (chart.patient_id, ("appointments", "receipts")))
    other, _other_chart = patient_with_chart(clinic, full_name="Outra Pessoa")
    stranger = portal.another("stranger", other.sysid)
    unlinked = portal.another("unlinked")
    for user in (driver, stranger, unlinked):
        assert portal.closed(plan_id, user) and portal.plans(user) == ()
    # The link taken back closes the page on the next request.
    link(portal.person, clinic.org_a)
    assert portal.closed(plan_id)
    # A member who is no external person does not reach the portal, whatever she reads in the clinic.
    with clinic.as_user(clinic.a.nutritionist) as actor, pytest.raises(Forbidden):
        PlanService().portal_plans(actor=actor)


def test_a_person_of_two_patients_chooses_by_name(portal):
    clinic = portal.clinic
    child, child_chart = patient_with_chart(clinic, full_name="Ana Criança", birth_date=date(2018, 2, 1))
    mine = deliver(clinic, portal.build()).header.sysid
    theirs = deliver(clinic, portal.build(child_chart, key="child")).header.sysid
    mother = portal.another("mother", portal.chart.patient_id, child.sysid)
    client = Client()
    client.force_login(mother)
    for name, one in (("plan", "plan_of"), ("shopping", "shopping_of")):
        text = client.get(portal.url(name)).content.decode()
        assert text.index("Ana Criança") < text.index("Paciente de Teste")
        assert portal.url(one, mine) in text and portal.url(one, theirs) in text
    assert "Ana Criança" in client.get(portal.url("plan_of", theirs)).content.decode()
    assert portal.closed(theirs)  # the patient alone does not read the child's


def test_a_restricted_patient_and_a_withdrawn_consent_close_the_plan(portal):
    clinic, patient_id = portal.clinic, portal.chart.patient_id
    plan_id = deliver(clinic, portal.build()).header.sysid
    patients = PatientService()

    def restrict(value):
        with clinic.as_user(clinic.a.admin) as admin:
            revision = patients.summary(actor=admin, patient_id=patient_id).revision
            patients.restrict_processing(
                actor=admin, patient_id=patient_id, restricted=value, expected_revision=revision
            )

    restrict(True)
    assert portal.closed(plan_id)
    restrict(False)
    assert len(portal.plans()) == 1
    with clinic.as_user(clinic.a.reception) as actor:
        consent = patients.grant_consent(
            actor=actor,
            patient_id=patient_id,
            purpose="med_nutrition.patient_app",
            collected_via="paper",
            idempotency_key="consent",
        )
    assert len(portal.plans()) == 1
    with clinic.as_user(clinic.a.reception) as actor:
        patients.revoke_consent(actor=actor, consent_id=consent.sysid, expected_revision=consent.revision)
    assert portal.closed(plan_id)


def test_the_shopping_list_of_the_days_with_the_recipes_of_the_delivery(portal):
    clinic, foods = portal.clinic, portal.foods
    with clinic.as_user(clinic.a.nutritionist) as actor:
        recipe = FoodService().create_recipe(actor=actor, data=RecipeInput(name="Arroz-doce", servings=2))
        recipe = FoodService().add_recipe_item(
            actor=actor, recipe_id=recipe.sysid, ref=foods["rice"].ref, grams=Decimal(60), expected_revision=1
        )
        recipe = FoodService().add_recipe_item(
            actor=actor, recipe_id=recipe.sysid, ref=foods["milk"].ref, grams=Decimal(140), expected_revision=2
        )
    info = portal.build(finalize=False, meals=(("Almoço", (("rice", "150"),)),))
    with clinic.as_user(clinic.a.nutritionist) as actor:
        for data in (
            PlanItemInput(recipe.ref, Decimal(1), measure="serving"),
            PlanItemInput(foods["pasta"].ref, Decimal(2), measure="serving"),
        ):
            info = PlanService().add_item(
                actor=actor,
                plan_id=info.header.sysid,
                meal_id=info.meals[0].sysid,
                data=data,
                expected_revision=info.header.revision,
            )
        info = PlanService().finalize(actor=actor, plan_id=info.header.sysid, expected_revision=info.header.revision)
        expected = PlanService().shopping_list(actor=actor, plan_id=info.header.sysid, days=7)
    deliver(clinic, info)
    plan_id = info.header.sysid
    with acting_external(portal.person, clinic.org_a) as actor:
        found = PlanService().portal_shopping(actor=actor, plan_id=plan_id)
        for days in (0, 32, True):
            with pytest.raises(InvalidInput):
                PlanService().portal_shopping(actor=actor, plan_id=plan_id, days=days)
    assert found.groups == expected.groups and "Arroz-doce" not in repr(found)  # opened into rice and milk
    # The recipe changed after the delivery: the patient keeps the list of the plan that was handed over.
    with clinic.as_user(clinic.a.nutritionist) as actor:
        FoodService().add_recipe_item(
            actor=actor, recipe_id=recipe.sysid, ref=foods["pasta"].ref, grams=Decimal(500), expected_revision=3
        )
    with acting_external(portal.person, clinic.org_a) as actor:
        assert PlanService().portal_shopping(actor=actor, plan_id=plan_id).groups == expected.groups
    page = portal.client.get(portal.url("shopping_of", plan_id), {"days": "14"})
    text = page.content.decode()
    assert "Macarrão da casa, 28 × Escumadeira (1.260 g)" in text and 'type="checkbox"' in text
    assert "Set-Cookie" not in page.headers and "<form" not in text.split("<main")[1]  # the marks go nowhere
    assert "med_nutrition/portal_shopping.js" in text and "data-shopping-note hidden" in text
    for asked in ("5", "x", "-1", ""):
        assert portal.client.get(portal.url("shopping_of", plan_id), {"days": asked}).context["info"].days == 7


def test_a_plan_of_free_text_has_no_shopping_list(portal):
    clinic, service = portal.clinic, PlanService()
    with clinic.as_user(clinic.a.nutritionist) as actor:
        info = service.draft(
            actor=actor, chart_id=portal.chart.sysid, kind="free", starts_on=clinic_day(), idempotency_key="free"
        )
        info = service.add_meal(
            actor=actor,
            plan_id=info.header.sysid,
            label="Almoço",
            free_text="Prato colorido.",
            expected_revision=info.header.revision,
        )
        info = service.finalize(actor=actor, plan_id=info.header.sysid, expected_revision=info.header.revision)
    deliver(clinic, info)
    text = portal.client.get(portal.url("plan")).content.decode()
    assert "Prato colorido." in text and "Lista de compras" not in text
    assert portal.client.get(portal.url("shopping_of", info.header.sysid)).status_code == 404
    assert "Nenhuma lista de compras" in portal.client.get(portal.url("shopping")).content.decode()


def test_the_pdf_is_the_document_of_the_chart_and_goes_to_its_trail(portal):
    from applications.med_nutrition.tests.helpers import admin_trail
    from skeleton.testing.documents import pdf_engine_double
    from skeleton.testing.jobs import run_pending_jobs

    clinic = portal.clinic
    delivered = deliver(clinic, portal.build())
    pdf = portal.url("plan_pdf", delivered.header.sysid)
    waiting = portal.client.get(pdf, follow=True)
    assert "ainda está sendo preparado" in waiting.content.decode()
    with pdf_engine_double():
        run_pending_jobs()
    ready = portal.client.get(pdf)
    assert ready.status_code == 302 and "/documents/" in ready["Location"]
    assert portal.client.get(ready["Location"]).status_code == 200
    rows = [row for row in admin_trail(clinic, portal.chart.sysid) if row.action == "print_document"]
    assert rows and {row.target_id for row in rows} == {delivered.document_id}


@pytest.mark.usefixtures("steady_appearance")
def test_the_pages_read_the_same_number_of_times_for_a_longer_plan(portal):
    clinic = portal.clinic
    child, child_chart = patient_with_chart(clinic, full_name="Ana Criança")
    short = deliver(clinic, portal.build()).header.sysid
    meals = tuple((f"Refeição {number}", (("rice", "100"), ("milk", "200"), ("pasta", "90"))) for number in range(4))
    long = deliver(clinic, portal.build(child_chart, key="long", meals=meals)).header.sysid
    link(portal.person, clinic.org_a, portal.chart.patient_id, child.sysid)

    def queries(url):
        portal.client.get(url)
        with CaptureQueriesContext(
            connection,
        ) as found:
            assert portal.client.get(url).status_code == 200
        return len(found)

    for name in ("plan_of", "shopping_of"):
        assert queries(portal.url(name, short)) == queries(portal.url(name, long))


@pytest.mark.parametrize("method", ["portal_plans", "portal_plan", "portal_shopping", "portal_plan_pdf_url"])
def test_each_method_keeps_the_portal_contract_of_the_core(portal, method):
    clinic = portal.clinic
    plan_id = deliver(clinic, portal.build()).header.sysid
    grant_external_access(clinic.org_a, clinic.a.admin, app_label="nutri_reference")
    scenario = ExternalScenario(
        clinic.org_a,
        clinic.org_b,
        clinic.a.admin,
        portal.person,
        clinic.a.admin,
        _person("outsider"),
        member=clinic.a.reception,
    )

    @contextmanager
    def disabled():
        from skeleton.testing.slots import _app_disabled

        with _app_disabled(scenario, "med_nutrition"):
            yield

    arguments = {} if method == "portal_plans" else {"plan_id": plan_id}
    assert_external_contract(
        PlanService,
        method,
        scenario=scenario,
        call=lambda actor: getattr(PlanService(), method)(actor=actor, **arguments),
        unlinked=lambda found: found == (),
        disabled=disabled,
    )
    with disabled():
        assert portal.client.get(portal.url("plan")).status_code == 404
    assert portal.client.get(portal.url("plan")).status_code == 200


def test_the_cards_of_the_portal_home_pass_the_slot_contract(portal):
    """The core's kit, with the contribution moved to a slot of the same shape: the portal's app, which owns
    ``med_portal.home_links``, is in another repository."""
    from types import SimpleNamespace

    from skeleton.system import slots
    from skeleton.testing.slots import SLOT_CONTRACT_STEPS, assert_slot_contract, isolated_slots, resolve_slot_for

    clinic = portal.clinic
    original = slots.get_contribution("med_nutrition.portal_plan")
    assert original.slot == "med_portal.home_links"
    grant_external_access(clinic.org_b, portal.person, app_label="nutri_reference")
    nobody = portal.another("nobody")

    def subject(organization):
        if organization.pk == clinic.org_b.pk:
            from applications.med_nutrition.tests.test_slots import document_subject

            both = SimpleNamespace(clinic=clinic)
            from applications.med_nutrition.tests.helpers import setup_workspace

            setup_workspace(clinic, clinic.b)
            document_id = document_subject(both, organization)["document_id"]
            with clinic.as_user(clinic.b.nutritionist, organization) as actor:
                from applications.med_nutrition.models import MealPlan

                row = MealPlan.objects.get(document_id=document_id)
                PlanService().deliver(actor=actor, plan_id=row.pk, channel="portal", expected_revision=row.revision)
            link(portal.person, organization, row.patient_id)
        elif not portal.plans():
            deliver(clinic, portal.build())
        return {"organization_id": organization.pk}

    with isolated_slots():
        slots.declare_slot(
            slots.Slot(
                name="nutri_reference.home_links",
                owner_app="nutri_reference",
                kind="highlight",
                subject=("organization_id",),
                label="Outros serviços",
                audience="external",
                limit=12,
            )
        )
        del slots._contributions["med_nutrition.portal_plan"]
        slots.contribute(replace(original, slot="nutri_reference.home_links"))
        steps = assert_slot_contract(
            "med_nutrition.portal_plan",
            scenario=SimpleNamespace(a=clinic.org_a, b=clinic.org_b, admin_a=clinic.a.admin),
            subject_factory=subject,
            allowed_actor=portal.person,
            denied_actor=nobody,
        )
        (item,) = resolve_slot_for(
            "nutri_reference.home_links",
            actor=portal.person,
            organization=clinic.org_a,
            organization_id=clinic.org_a.pk,
        )
    assert steps == (*SLOT_CONTRACT_STEPS,)
    assert [(card.label, card.value) for card in item.data] == [
        ("Meu plano alimentar", "Refeições e quantidades"),
        ("Lista de compras", "Para a semana"),
    ]
