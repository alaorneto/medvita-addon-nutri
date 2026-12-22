"""Supplement catalog, prescriptions under the council scope, issue as a document of the chart, and the scope of
the Core's lab orders (#40 to #42)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound
from skeleton.testing.service_api import assert_service_contract

from ..service_api import (
    NutritionService,
    PrescriptionItemInput,
    PrescriptionService,
    ProductInput,
    ProductService,
)
from .helpers import load_scope_catalog, patient_with_chart, setup_workspace

VITAMIN_D = ProductInput(
    name="Vitamina D 2.000 UI",
    kind="compounded",
    category="vitamins",
    ingredients=(("vitamin_d3", Decimal("50"), "mcg"),),
    unit_label="cápsula",
)
WHEY = ProductInput(
    name="Whey da marca X", kind="commercial", category="proteins", ingredients=(("whey_protein", Decimal("30"), "g"),)
)


def _crn_admin(clinic):
    from applications.med_scheduling.service_api import SchedulingService

    with clinic.as_user(clinic.a.admin) as admin:
        SchedulingService().register_professional(
            actor=admin,
            display_name="Nut. Admin",
            council="crn",
            council_number="99999",
            council_region=3,
            membership_user_id=clinic.a.admin.pk,
            idempotency_key="admin-crn",
        )


def _select(clinic, *pairs):
    _crn_admin(clinic)
    with clinic.as_user(clinic.a.admin) as admin:
        token = NutritionService().scope_version(actor=admin).token
        return NutritionService().set_scope(actor=admin, enabled=pairs, expected_token=token)


@pytest.fixture
def rx(clinic):
    load_scope_catalog()
    setup_workspace(clinic)
    setup_workspace(clinic, clinic.b)
    _patient, chart = patient_with_chart(clinic, birth_date=date(1990, 6, 1), sex="female")
    with clinic.as_user(clinic.a.nutritionist) as actor:
        products = {
            "d": ProductService().create(actor=actor, data=VITAMIN_D, idempotency_key="d"),
            "whey": ProductService().create(actor=actor, data=WHEY, idempotency_key="whey"),
        }
    return clinic, chart, products


def test_service_contracts():
    assert_service_contract(ProductService)
    assert_service_contract(PrescriptionService)


def test_products_catalog_validation_and_isolation(rx):
    clinic, _chart, products = rx
    with clinic.as_user(clinic.a.nutritionist) as actor:
        for data, field in (
            (
                ProductInput("X", "compounded", "vitamins", (("unobtainium", Decimal(1), "mg"),)),
                "ingredients.unobtainium",
            ),
            (ProductInput("X", "compounded", "", (("iron", Decimal(1), "mg"),)), "category"),
            (ProductInput("X", "bulk", "minerals", (("iron", Decimal(1), "mg"),)), "kind"),
            (ProductInput("X", "compounded", "minerals", (("iron", Decimal(1), "mcg"),)), "ingredients.iron"),
        ):
            with pytest.raises(InvalidInput) as refused:
                ProductService().create(actor=actor, data=data, idempotency_key=f"bad-{field}")
            assert field in refused.value.errors
        listed = {item.name: item for item in ProductService().products(actor=actor)}
        assert set(listed) == {"Vitamina D 2.000 UI", "Whey da marca X"}
        assert not listed["Whey da marca X"].allowed  # nothing selected for the CRN yet
        updated = ProductService().update(
            actor=actor,
            product_id=products["whey"].sysid,
            data=WHEY,
            is_active=False,
            expected_revision=products["whey"].revision,
        )
        assert not updated.is_active and len(ProductService().products(actor=actor)) == 1
    with clinic.as_user(clinic.b.nutritionist, clinic.b.organization) as actor:
        assert ProductService().products(actor=actor, include_inactive=True) == ()
        with pytest.raises(NotFound):
            ProductService().update(actor=actor, product_id=products["d"].sysid, data=VITAMIN_D, expected_revision=1)
    with clinic.as_user(clinic.a.doctor) as actor:
        ingredients = {item.code: item for item in ProductService().ingredients(actor=actor)}
        assert ingredients["vitamin_d3"].allowed and ingredients["vitamin_d3"].unit == "mcg"


def test_rn07_rn08_council_matrix_and_the_marked_item(rx):
    clinic, chart, products = rx
    formula = PrescriptionItemInput(
        category="vitamins",
        display_name="Vitamina D manipulada",
        formula=(("vitamin_d3", Decimal("25"), "mcg"),),
        unit_label="cápsula",
    )
    injectable = PrescriptionItemInput(
        category="injectable",
        display_name="B12 injetável",
        formula=(("vitamin_b12", Decimal("1000"), "mcg"),),
        route="intramuscular",
    )
    service = PrescriptionService()
    with clinic.as_user(clinic.a.nutritionist) as actor:
        draft = service.draft(actor=actor, chart_id=chart.sysid, idempotency_key="r1")
        assert draft.header.code.startswith("S")
        # Without a selection the nutritionist prescribes nothing (fail closed).
        with pytest.raises(Forbidden) as refused:
            service.add_item(
                actor=actor, prescription_id=draft.header.sysid, data=formula, expected_revision=draft.header.revision
            )
        assert refused.value.code == "council_scope"
    selection = _select(
        clinic,
        ("supplement_category", "vitamins"),
        ("product_type", "compounded"),
        ("ingredient", "vitamin_d3"),
    )
    with clinic.as_user(clinic.a.nutritionist) as actor:
        info = service.add_item(
            actor=actor, prescription_id=draft.header.sysid, data=formula, expected_revision=draft.header.revision
        )
        info = service.add_item(
            actor=actor,
            prescription_id=draft.header.sysid,
            data=PrescriptionItemInput(product_id=products["d"].sysid, quantity=Decimal("1")),
            expected_revision=info.header.revision,
        )
        assert [item.allowed for item in info.items] == [True, True]
        for data in (injectable, PrescriptionItemInput(product_id=products["whey"].sysid)):
            with pytest.raises(Forbidden) as refused:
                service.add_item(
                    actor=actor, prescription_id=draft.header.sysid, data=data, expected_revision=info.header.revision
                )
            assert refused.value.code == "council_scope"
    # Unchecking the ingredient marks the draft's items and the issue is refused.
    with clinic.as_user(clinic.a.admin) as admin:
        NutritionService().set_scope(
            actor=admin,
            enabled=(("supplement_category", "vitamins"), ("product_type", "compounded")),
            expected_token=selection.token,
        )
    with clinic.as_user(clinic.a.nutritionist) as actor:
        info = service.prescription(actor=actor, prescription_id=draft.header.sysid)
        assert [item.allowed for item in info.items] == [False, False]
        with pytest.raises(Forbidden) as refused:
            service.issue(actor=actor, prescription_id=draft.header.sysid, expected_revision=info.header.revision)
        assert refused.value.code == "council_scope"
    # The physician (CRM) prescribes everything, injectables included.
    with clinic.as_user(clinic.a.nutrologist) as actor:
        other = service.draft(actor=actor, chart_id=chart.sysid, idempotency_key="r2")
        other = service.add_item(
            actor=actor, prescription_id=other.header.sysid, data=injectable, expected_revision=other.header.revision
        )
        assert other.items[0].allowed and other.items[0].route == "intramuscular"
        with pytest.raises(Forbidden):
            service.add_item(
                actor=actor, prescription_id=draft.header.sysid, data=formula, expected_revision=info.header.revision
            )


def test_issue_as_a_document_with_council_and_ul_alert(rx):
    from applications.med_records.service_api import RecordsService

    clinic, chart, products = rx
    _select(clinic, ("supplement_category", "vitamins"), ("product_type", "compounded"), ("ingredient", "vitamin_d3"))
    service = PrescriptionService()
    with clinic.as_user(clinic.a.nutritionist) as actor:
        info = service.draft(actor=actor, chart_id=chart.sysid, idempotency_key="r1")
        with pytest.raises(Conflict) as empty:
            service.issue(actor=actor, prescription_id=info.header.sysid, expected_revision=info.header.revision)
        assert empty.value.code == "empty"
        info = service.add_item(
            actor=actor,
            prescription_id=info.header.sysid,
            data=PrescriptionItemInput(product_id=products["d"].sysid, quantity=Decimal("3"), duration_days=60),
            expected_revision=info.header.revision,
        )
        (alert,) = info.alerts
        assert (alert.ingredient, alert.daily, alert.ul) == ("vitamin_d3", Decimal("150"), Decimal(100))
        with pytest.raises(Conflict) as refused:
            service.issue(actor=actor, prescription_id=info.header.sysid, expected_revision=info.header.revision)
        assert refused.value.code == "dose_alerts"
        info = service.set_guidance(
            actor=actor,
            prescription_id=info.header.sysid,
            patient_guidance="Tomar após o almoço.",
            expected_revision=info.header.revision,
        )
        issued = service.issue(
            actor=actor,
            prescription_id=info.header.sysid,
            acknowledge_alerts=True,
            expected_revision=info.header.revision,
        )
        assert issued.sealed and issued.header.status == "issued" and issued.acknowledged_alerts == ("vitamin_d3",)
        assert issued.scope_token and issued.council_label
        document = RecordsService().document(actor=actor, document_id=issued.document_id)
        assert document.header.issued and document.header.kind == "med_nutrition.supplement_prescription"
        assert issued.council_label.startswith("CRN-") and issued.council_label in document.body  # council and state
        assert "Colecalciferol (D3): 50 mcg (2.000 UI) por cápsula" in document.body and "por 60 dias" in document.body
        assert RecordsService().verify_document(actor=actor, document_id=issued.document_id).valid
        with pytest.raises(Conflict) as sealed:
            service.remove_item(
                actor=actor,
                prescription_id=issued.header.sysid,
                item_id=issued.items[0].sysid,
                expected_revision=issued.header.revision,
            )
        assert sealed.value.code == "issued"
        # A later change of the selection does not touch what was issued.
        again = service.prescription(actor=actor, prescription_id=issued.header.sysid)
        assert again.seal_digest == issued.seal_digest
        copy = service.supersede(actor=actor, prescription_id=issued.header.sysid, idempotency_key="r2")
        assert copy.supersedes_id == issued.header.sysid and len(copy.items) == 1 and copy.skipped == 0
        template = service.create_template(
            actor=actor,
            prescription_id=issued.header.sysid,
            name="Gestante",
            protocol="pregnancy",
            idempotency_key="t1",
        )
        from_template = service.draft(
            actor=actor, chart_id=chart.sysid, template_id=template.sysid, idempotency_key="r3"
        )
        assert len(from_template.items) == 1 and from_template.protocol_id == template.sysid
    for user in (clinic.a.reception, clinic.a.finance):
        with clinic.as_user(user) as actor, pytest.raises(NotFound):
            service.prescription(actor=actor, prescription_id=issued.header.sysid)


def test_without_a_professional_record_nothing_is_prescribed(rx):
    clinic, chart, _products = rx
    service = PrescriptionService()
    # The administrator reads and writes the chart but has no professional record.
    with clinic.as_user(clinic.a.admin) as actor:
        try:
            info = service.draft(actor=actor, chart_id=chart.sysid, idempotency_key="adm")
        except (NotFound, Forbidden):
            pytest.skip("the administrator does not write the shared archive in this clinic")
        with pytest.raises(Forbidden):
            service.add_item(
                actor=actor,
                prescription_id=info.header.sysid,
                data=PrescriptionItemInput(
                    category="vitamins", display_name="D", formula=(("vitamin_d3", Decimal("25"), "mcg"),)
                ),
                expected_revision=info.header.revision,
            )


def test_lab_scope_follows_the_selection(rx):
    from django.apps import apps
    from django.core.management import call_command

    from applications.med_records.service_api import RecordsService

    clinic, chart, _products = rx
    catalog = f"{apps.get_app_config('med_records').path}/refdata/lab_catalog_v1.csv"
    call_command("load_lab_catalog", catalog, "--version", "v1", "--confirm", verbosity=0)
    _select(
        clinic,
        ("lab_panel", "thyroid"),
        ("lab_marker", "tsh"),
        ("lab_marker", "free_t4"),
    )
    records = RecordsService()
    with clinic.as_user(clinic.a.nutritionist) as actor:
        order = records.draft_lab_order(actor=actor, chart_id=chart.sysid, idempotency_key="o1")
        with pytest.raises(Forbidden) as refused:
            records.add_lab_order_items(
                actor=actor,
                order_id=order.header.sysid,
                panel_code="lipid_profile",
                expected_revision=order.header.revision,
            )
        assert refused.value.code == "lab_scope"
        order = records.add_lab_order_items(
            actor=actor, order_id=order.header.sysid, panel_code="thyroid", expected_revision=order.header.revision
        )
        assert {item.marker_code for item in order.items} <= {"tsh", "free_t4"} and order.items
    with clinic.as_user(clinic.a.nutrologist) as actor:
        order = records.draft_lab_order(actor=actor, chart_id=chart.sysid, idempotency_key="o2")
        order = records.add_lab_order_items(
            actor=actor,
            order_id=order.header.sysid,
            panel_code="lipid_profile",
            expected_revision=order.header.revision,
        )
        assert order.items
    with clinic.app_disabled("med_nutrition"), clinic.as_user(clinic.a.nutritionist) as actor:
        order = records.draft_lab_order(actor=actor, chart_id=chart.sysid, idempotency_key="o3")
        order = records.add_lab_order_items(
            actor=actor,
            order_id=order.header.sysid,
            panel_code="lipid_profile",
            expected_revision=order.header.revision,
        )
        assert order.items  # without the Nutri its rule no longer applies


def test_pages_prescribe_as_nutritionist_and_as_nutrologist(rx):
    from django.test import Client
    from django.urls import reverse

    clinic, chart, products = rx
    _select(clinic, ("supplement_category", "vitamins"), ("product_type", "compounded"), ("ingredient", "vitamin_d3"))

    def client_for(user):
        client = Client()
        client.force_login(user)
        return client

    nutritionist = client_for(clinic.a.nutritionist)
    catalog = reverse("med_nutrition:products", args=(clinic.a.pk,))
    assert nutritionist.get(catalog).status_code == 200
    created = nutritionist.post(
        catalog,
        {
            "name": "Ferro quelato",
            "kind": "compounded",
            "category": "minerals",
            "unit_label": "cápsula",
            "default_route": "oral",
            "ingredient_0": "iron",
            "amount_0": "14",
        },
    )
    assert created.status_code == 302 and b"Ferro quelato" in nutritionist.get(catalog).content
    new = reverse("med_nutrition:prescription_new", args=(clinic.a.pk, chart.sysid))
    patient_page = reverse("med_nutrition:patient_section", args=(clinic.a.pk, chart.patient_id))
    assert nutritionist.get(new)["Location"] == patient_page  # the address used to be a form of its own
    started = nutritionist.post(new)
    assert started.status_code == 302
    edit = started["Location"]
    page = nutritionist.get(edit)
    assert page.status_code == 200 and "no-store" in page["Cache-Control"]
    # What the selection does not free never shows: the whey, the iron formula, the iron ingredient, injectables.
    assert b"Vitamina D 2.000 UI" in page.content
    for hidden in ("Whey da marca X", "Ferro quelato", 'value="iron"', "Injetável"):
        assert hidden.encode() not in page.content, hidden
    prescription_id = edit.rstrip("/").split("/")[-2]
    added = nutritionist.post(
        edit,
        {
            "action": "add",
            "revision": 1,
            "what": "formula",
            "display_name": "D manipulada",
            "category": "vitamins",
            "unit_label": "cápsula",
            "route": "oral",
            "ingredient_0": "vitamin_d3",
            "amount_0": "25",
            "quantity": "1",
            "times_per_day": "1",
            "duration_days": "30",
        },
    )
    assert added.status_code == 302
    # A crafted POST with an ingredient out of the scope is refused.
    refused = nutritionist.post(
        edit,
        {
            "action": "add",
            "revision": 2,
            "what": "formula",
            "quantity": "1",
            "times_per_day": "1",
            "display_name": "Ferro",
            "category": "vitamins",
            "ingredient_0": "iron",
            "amount_0": "14",
        },
    )
    assert refused.status_code == 400 and "ingredient_0" in refused.context["form"].errors
    with clinic.as_user(clinic.a.nutritionist) as actor:
        info = PrescriptionService().prescription(actor=actor, prescription_id=prescription_id)
    assert [item.display_name for item in info.items] == ["D manipulada"]
    command = reverse("med_nutrition:prescription_command", args=(clinic.a.pk, prescription_id))
    assert nutritionist.post(command, {"action": "issue", "revision": info.header.revision}).status_code == 302
    view = reverse("med_nutrition:prescription", args=(clinic.a.pk, prescription_id))
    read = nutritionist.get(view)
    assert "Abrir documento no prontuário" in read.content.decode()
    assert "25 mcg (1.000 UI) por cápsula" in read.content.decode()
    printed = nutritionist.get(view + "?print=1")
    assert printed.status_code == 200 and b"CRN-" in printed.content and b"1.000 UI" in printed.content
    nutrologist = client_for(clinic.a.nutrologist)
    other = nutrologist.post(new)
    assert other.status_code == 302
    page = nutrologist.get(other["Location"])
    assert "Injetável".encode() in page.content and b"Whey da marca X" in page.content
    assert "Prescrições de suplementos".encode() in nutritionist.get(patient_page).content
    for user in (clinic.a.reception, clinic.a.finance):
        assert client_for(user).get(view).status_code == 404
        assert client_for(user).get(new).status_code == 404


def test_a_template_enters_the_open_draft_and_a_high_dose_is_corrected_on_its_row(rx):
    from django.test import Client
    from django.urls import reverse

    clinic, chart, products = rx
    _select(clinic, ("supplement_category", "vitamins"), ("product_type", "compounded"), ("ingredient", "vitamin_d3"))
    service = PrescriptionService()
    with clinic.as_user(clinic.a.nutrologist) as actor:  # a physician may prescribe the whey, the nutritionist not
        info = service.draft(actor=actor, chart_id=chart.sysid, idempotency_key="t")
        for key in ("d", "whey"):
            info = service.add_item(
                actor=actor,
                prescription_id=info.header.sysid,
                data=PrescriptionItemInput(product_id=products[key].sysid, quantity=Decimal(1)),
                expected_revision=info.header.revision,
            )
        template = service.create_template(
            actor=actor, prescription_id=info.header.sysid, name="Base", protocol="other", idempotency_key="tpl"
        )
        other_draft = info
    client = Client()
    client.force_login(clinic.a.nutritionist)
    new = reverse("med_nutrition:prescription_new", args=(clinic.a.pk, chart.sysid))
    edit = client.post(new)["Location"]
    prescription_id = edit.rstrip("/").split("/")[-2]
    assert "Base" in client.get(f"{edit}?template=1").content.decode()
    values = {"action": "template", "template_id": str(template.sysid), "revision": 1}
    text = client.post(edit, values, follow=True).content.decode()
    assert "1 item ficou de fora" in text and "50 mcg (2.000 UI) por cápsula" in text

    def current():
        with clinic.as_user(clinic.a.nutritionist) as actor:
            return service.prescription(actor=actor, prescription_id=prescription_id)

    (item,) = current().items
    correct = {"action": "save", "item_id": str(item.sysid), "times_per_day": "1", "product_id": item.product_ref}
    high = {**correct, "quantity": "5", "revision": current().header.revision}
    assert client.post(edit, high).status_code == 302
    text = client.get(edit).content.decode()
    assert "250 mcg (10.000 UI) por dia. O limite para a idade é 100 mcg (4.000 UI)." in text
    assert "Corrigir dose" in text and "Vi a dose fora do limite" in text
    assert client.get(f"{edit}?item={item.sysid}").context["form"]["quantity"].value() == Decimal(5)
    assert client.post(edit, {**correct, "quantity": "0", "revision": 1}).status_code == 400
    assert client.post(edit, {**correct, "quantity": "1", "revision": 1}).status_code == 302  # stale: nothing changes
    assert current().alerts
    assert client.post(edit, {**correct, "quantity": "1", "revision": current().header.revision}).status_code == 302
    assert not current().alerts
    revision = current().header.revision
    with clinic.as_user(clinic.a.nutritionist) as actor:
        with pytest.raises(Conflict):
            service.apply_template(
                actor=actor, prescription_id=prescription_id, template_id=template.sysid, expected_revision=1
            )
        with pytest.raises(Forbidden):  # the draft of another professional
            service.apply_template(
                actor=actor,
                prescription_id=other_draft.header.sysid,
                template_id=template.sysid,
                expected_revision=other_draft.header.revision,
            )
        with pytest.raises(NotFound):
            service.apply_template(
                actor=actor, prescription_id=prescription_id, template_id=chart.sysid, expected_revision=revision
            )
    for user, side in ((clinic.a.reception, None), (clinic.b.nutritionist, clinic.org_b)):
        with clinic.as_user(user, side) if side else clinic.as_user(user) as actor, pytest.raises(NotFound):
            service.apply_template(
                actor=actor, prescription_id=prescription_id, template_id=template.sysid, expected_revision=revision
            )
