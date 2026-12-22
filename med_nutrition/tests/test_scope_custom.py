"""Items the organization adds to the list of what the nutritionist may use, with a daily range (#89, RN-08, RF-27)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from django.test import Client
from django.urls import reverse

from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound

from ..calc.supplements import BANDS, Ingredient, dose_alerts
from ..service_api import NutritionService, PrescriptionItemInput, PrescriptionService, ScopeItemInput
from .helpers import load_scope_catalog, patient_with_chart, setup_workspace
from .test_prescriptions import _crn_admin


def service():
    return NutritionService()


def test_rf27_the_daily_range_alerts_below_and_above():
    herb = Ingredient(
        "org.ashwagandha", "Ashwagandha", "org.adapt", "mg", (None,) * len(BANDS), "", Decimal(300), Decimal(600)
    )
    catalog = {herb.code: herb}
    rows = (("org.ashwagandha", Decimal(250), "mg"),)
    assert dose_alerts((("a", rows, Decimal(1), 2),), age_months=400, catalog=catalog) == ()  # 500 mg/day
    (above,) = dose_alerts((("a", rows, Decimal(1), 3),), age_months=400, catalog=catalog)  # 750
    assert (above.kind, above.daily, above.ul) == ("above_range", Decimal(750), Decimal(600))
    (below,) = dose_alerts((("a", rows, Decimal(1), 1),), age_months=400, catalog=catalog)  # 250
    assert (below.kind, below.ul) == ("below_range", Decimal(300))


@pytest.fixture
def custom(clinic):
    load_scope_catalog()
    setup_workspace(clinic)
    setup_workspace(clinic, clinic.b)
    return clinic


def _add(actor, key, **values):
    return service().add_scope_item(actor=actor, data=ScopeItemInput(**values), idempotency_key=key)


def test_rn08_who_adds_an_item(custom):
    clinic = custom
    category = ScopeItemInput(kind="supplement_category", label="Adaptógenos")
    for user in (clinic.a.admin, clinic.a.nutritionist, clinic.a.reception):  # no CRN, or no apps.manage
        with clinic.as_user(user) as actor, pytest.raises((Forbidden, NotFound)):
            service().add_scope_item(actor=actor, data=category, idempotency_key="c")
    _crn_admin(clinic)
    with clinic.as_user(clinic.a.admin) as actor:
        item = service().add_scope_item(actor=actor, data=category, idempotency_key="c")
        assert item.custom and item.code == "org.adaptogenos" and not item.enabled
        assert service().add_scope_item(actor=actor, data=category, idempotency_key="c").sysid == item.sysid
        with pytest.raises(InvalidInput) as repeated:
            service().add_scope_item(actor=actor, data=category, idempotency_key="other")
        assert "label" in repeated.value.errors
    with clinic.as_user(clinic.b.nutritionist, clinic.b.organization) as actor:
        assert not [row for row in service().scope_items(actor=actor) if row.custom]


@pytest.mark.parametrize(
    ("values", "field"),
    [
        ({"kind": "lab_marker", "label": "X"}, "kind"),
        ({"kind": "ingredient", "label": "X", "category": "nope", "unit": "mg"}, "category"),
        ({"kind": "ingredient", "label": "X", "category": "vitamins", "unit": "kg"}, "unit"),
        ({"kind": "ingredient", "label": "X", "category": "vitamins", "unit": "mg", "daily_min": "-1"}, "daily_min"),
        (
            {
                "kind": "ingredient",
                "label": "X",
                "category": "vitamins",
                "unit": "mg",
                "daily_min": "9",
                "daily_max": "3",
            },
            "daily_max",
        ),
        ({"kind": "supplement_category", "label": "X", "unit": "mg"}, "kind"),
        ({"kind": "ingredient", "label": "", "category": "vitamins", "unit": "mg"}, "label"),
    ],
)
def test_an_invalid_item_names_the_field(custom, values, field):
    clinic = custom
    _crn_admin(clinic)
    with clinic.as_user(clinic.a.admin) as actor, pytest.raises(InvalidInput) as refused:
        _add(actor, "bad", **values)
    assert field in refused.value.errors


def test_rf27_a_selected_own_item_is_prescribed_with_the_range_alert(custom):
    clinic = custom
    _crn_admin(clinic)
    with clinic.as_user(clinic.a.admin) as actor:
        category = _add(actor, "c", kind="supplement_category", label="Adaptógenos")
        herb = _add(
            actor,
            "h",
            kind="phytotherapic",
            label="Ashwagandha",
            category=category.code,
            unit="mg",
            daily_min=Decimal(300),
            daily_max=Decimal(600),
        )
    _patient, chart = patient_with_chart(clinic, birth_date=date(1990, 6, 1), sex="female")
    formula = PrescriptionItemInput(
        category=category.code,
        display_name="Ashwagandha manipulada",
        formula=((herb.code, Decimal("250"), "mg"),),
        unit_label="cápsula",
        times_per_day=3,
    )
    rx = PrescriptionService()
    with clinic.as_user(clinic.a.nutritionist) as actor:
        draft = rx.draft(actor=actor, chart_id=chart.sysid, idempotency_key="r1")
        with pytest.raises(Forbidden):  # not selected yet: fail closed
            rx.add_item(
                actor=actor, prescription_id=draft.header.sysid, data=formula, expected_revision=draft.header.revision
            )
    with clinic.as_user(clinic.a.admin) as admin:
        token = service().scope_version(actor=admin).token
        service().set_scope(
            actor=admin,
            enabled=(
                ("supplement_category", category.code),
                ("phytotherapic", herb.code),
                ("product_type", "compounded"),
            ),
            expected_token=token,
        )
    with clinic.as_user(clinic.a.nutritionist) as actor:
        draft = rx.prescription(actor=actor, prescription_id=draft.header.sysid)
        info = rx.add_item(
            actor=actor, prescription_id=draft.header.sysid, data=formula, expected_revision=draft.header.revision
        )
        (alert,) = info.alerts
        assert (alert.kind, alert.daily, alert.ul) == ("above_range", Decimal(750), Decimal(600))
        with pytest.raises(Conflict) as refused:
            rx.issue(actor=actor, prescription_id=info.header.sysid, expected_revision=info.header.revision)
        assert refused.value.code == "dose_alerts"
        issued = rx.issue(
            actor=actor,
            prescription_id=info.header.sysid,
            acknowledge_alerts=True,
            expected_revision=info.header.revision,
        )
        assert issued.acknowledged_alerts == (herb.code,)
        from applications.med_records.service_api import RecordsService

        document = RecordsService().document(actor=actor, document_id=issued.document_id)
        assert "Ashwagandha: 250 mg por cápsula" in document.body


def test_deactivating_takes_the_item_out_of_the_selection(custom):
    clinic = custom
    _crn_admin(clinic)
    with clinic.as_user(clinic.a.admin) as admin:
        category = _add(admin, "c", kind="supplement_category", label="Adaptógenos")
        token = service().scope_version(actor=admin).token
        service().set_scope(actor=admin, enabled=(("supplement_category", category.code),), expected_token=token)
    with clinic.as_user(clinic.a.nutritionist) as actor:
        assert service().my_scope(actor=actor).allows("supplement_category", category.code)
    with clinic.as_user(clinic.a.admin) as admin:
        current = next(row for row in service().scope_items(actor=admin) if row.code == category.code)
        with pytest.raises(Conflict):
            service().set_scope_item_active(
                actor=admin, item_id=current.sysid, active=False, expected_revision=current.revision + 3
            )
        off = service().set_scope_item_active(
            actor=admin, item_id=current.sysid, active=False, expected_revision=current.revision
        )
        assert not off.is_active and not off.enabled
        with pytest.raises(InvalidInput):
            service().set_scope(
                actor=admin,
                enabled=(("supplement_category", category.code),),
                expected_token=service().scope_version(actor=admin).token,
            )
    with clinic.as_user(clinic.a.nutritionist) as actor:
        assert not service().my_scope(actor=actor).allows("supplement_category", category.code)
    with clinic.as_user(clinic.b.admin, clinic.b.organization) as actor, pytest.raises((Forbidden, NotFound)):
        service().set_scope_item_active(actor=actor, item_id=current.sysid, active=True, expected_revision=1)


def test_the_page_adds_and_deactivates_an_item(custom):
    clinic = custom
    address = reverse("med_nutrition:settings_scope", args=(clinic.a.pk,))
    client = Client()
    client.force_login(clinic.a.admin)
    data = {
        "action": "add_item",
        "kind": "ingredient",
        "label": "Magnésio quelato",
        "category": "minerals",
        "unit": "mg",
        "daily_max": "400",
    }
    assert client.post(address, data).status_code == 403  # the administrator has no CRN yet
    _crn_admin(clinic)
    refused = client.post(address, {**data, "daily_max": "muito"})
    assert refused.status_code == 400 and "daily_max" in refused.context["form"].errors
    assert client.post(address, data).status_code == 302
    page = client.get(address)
    item = next(row["item"] for row in page.context["custom_items"] if row["item"].label == "Magnésio quelato")
    assert item.daily_max == Decimal(400) and "Próprio da clínica".encode() in page.content
    toggle = {"action": "toggle_item", "item_id": str(item.sysid), "revision": item.revision, "active": "0"}
    done = client.post(address, toggle, follow=True)
    assert done.status_code == 200, done.status_code
    assert [str(m) for m in done.context["messages"]] == ["Item próprio atualizado."], [
        str(m) for m in done.context["messages"]
    ]
    page = client.get(address)
    assert not next(row["item"] for row in page.context["custom_items"] if row["item"].sysid == item.sysid).is_active
