"""The organization validates the formulas and the reference data (G1, decision of 2026-12-15)."""

from __future__ import annotations

import pytest
from django.test import Client
from django.urls import reverse

from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound

from .. import validation
from ..service_api import NutritionService
from .helpers import setup_workspace


def service():
    return NutritionService()


def test_the_catalog_has_every_formula_version_and_reference_file():
    from ..calc import registry

    formulas = {(item.code, item.version) for item in validation.formula_items()}
    assert formulas == {(spec.code, str(spec.version)) for spec in registry.all_specs()}
    assert all(len(item.fingerprint) == 64 for item in validation.formula_items() + validation.refdata_items())
    files = {item.code for item in validation.refdata_items()}
    assert files == {"dri", "mets", "supplement_ingredients", "allergen_synonyms", "who_growth"}
    # Every reference CSV of the package is in the catalog, except the scope list (the selection decides it).
    names = {path.name for path in validation.REFDATA_DIR.glob("*.csv")} - {"scope_catalog_v1.csv"}
    assert names == {name for _code, _version, name, _label, _source in validation.REFERENCE_FILES if "/" not in name}


def test_the_fingerprint_of_a_file_is_its_sha256():
    sums = dict(
        line.split(";")
        for line in (validation.REFDATA_DIR / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
        if line
    )
    for item in validation.refdata_items():
        name = next(name for code, _v, name, _l, _s in validation.REFERENCE_FILES if code == item.code)
        if name in sums:
            assert item.fingerprint == sums[name]


def _professional_admin(clinic, council: str, side=None) -> None:
    """The administrator of ``side`` gets an active professional record of ``council`` (she has ``apps.manage``)."""
    from applications.med_scheduling.service_api import SchedulingService

    side = side or clinic.a
    with clinic.as_user(side.admin, side.organization) as admin:
        SchedulingService().register_professional(
            actor=admin,
            display_name="Dra. Admin",
            council=council,
            council_number="12345",
            council_region=3,
            membership_user_id=side.admin.pk,
            idempotency_key=f"admin-{council}",
        )


def _item(actor, code="bmr.mifflin_st_jeor"):
    return next(item for item in service().validation_items(actor=actor) if item.code == code)


@pytest.fixture
def ready(clinic):
    setup_workspace(clinic)
    return clinic


def test_nothing_is_validated_until_a_professional_validates(ready):
    clinic = ready
    with clinic.as_user(clinic.a.nutritionist) as actor:
        items = service().validation_items(actor=actor)
        assert items and all(item.validation is None for item in items)
        assert service().validation_status(actor=actor).validations == ()


def test_who_validates(ready, subtests):
    clinic = ready
    with clinic.as_user(clinic.a.nutritionist) as actor:
        item = _item(actor)
    for label, user in (
        ("admin without professional record", clinic.a.admin),
        ("crn without apps.manage", clinic.a.nutritionist),
        ("crm without apps.manage", clinic.a.doctor),
        ("reception", clinic.a.reception),
    ):
        with subtests.test(label), clinic.as_user(user) as actor:
            assert not service().can_validate(actor=actor)
            with pytest.raises((Forbidden, NotFound)):
                service().validate(
                    actor=actor, kind=item.kind, code=item.code, version=item.version, fingerprint=item.fingerprint
                )
    _professional_admin(clinic, "crm")
    with subtests.test("crm with apps.manage"), clinic.as_user(clinic.a.admin) as actor:
        assert service().can_validate(actor=actor)
        info = service().validate(
            actor=actor,
            kind=item.kind,
            code=item.code,
            version=item.version,
            fingerprint=item.fingerprint,
            note="Conferida com o artigo",
        )
        assert info.validated_by_name == "Dra. Admin" and info.validated_by_council_label
        with pytest.raises(Conflict):
            service().validate(
                actor=actor, kind=item.kind, code=item.code, version=item.version, fingerprint=item.fingerprint
            )
    with clinic.as_user(clinic.a.nutritionist) as actor:
        assert _item(actor).validation is not None
        assert service().validation_status(actor=actor).get("formula", item.code, item.version) is not None


def test_a_crn_with_apps_manage_validates(ready):
    clinic = ready
    _professional_admin(clinic, "crn")
    with clinic.as_user(clinic.a.admin) as actor:
        item = _item(actor, "dri")
        service().validate(
            actor=actor, kind=item.kind, code=item.code, version=item.version, fingerprint=item.fingerprint
        )
    with clinic.as_user(clinic.a.nutritionist) as actor:
        assert service().validation_status(actor=actor).get("refdata", "dri", "v1") is not None


def test_another_content_or_an_unknown_item_is_refused(ready):
    clinic = ready
    _professional_admin(clinic, "crn")
    with clinic.as_user(clinic.a.admin) as actor:
        item = _item(actor)
        with pytest.raises(InvalidInput):
            service().validate(actor=actor, kind=item.kind, code=item.code, version=item.version, fingerprint="0" * 64)
        with pytest.raises(InvalidInput):
            service().validate(actor=actor, kind="formula", code="bmr.invented", version="1", fingerprint="0" * 64)
        with pytest.raises(InvalidInput):
            service().validate(
                actor=actor,
                kind=item.kind,
                code=item.code,
                version=item.version,
                fingerprint=item.fingerprint,
                note="x" * 301,
            )


def test_a_new_fingerprint_is_not_validated(ready, monkeypatch):
    clinic = ready
    _professional_admin(clinic, "crn")
    with clinic.as_user(clinic.a.admin) as actor:
        item = _item(actor, "mets")
        service().validate(
            actor=actor, kind=item.kind, code=item.code, version=item.version, fingerprint=item.fingerprint
        )
    # The same version with another content (a file edited in place) is not the validated one.
    monkeypatch.setattr(validation, "file_fingerprint", lambda name: "f" * 64)
    with clinic.as_user(clinic.a.nutritionist) as actor:
        assert service().validation_status(actor=actor).get("refdata", "mets", "v1") is None
        assert _item(actor, "mets").validation is None


def test_revoking_keeps_the_row(ready):
    from ..models import ReferenceValidation

    clinic = ready
    _professional_admin(clinic, "crn")
    with clinic.as_user(clinic.a.admin) as actor:
        item = _item(actor)
        info = service().validate(
            actor=actor, kind=item.kind, code=item.code, version=item.version, fingerprint=item.fingerprint
        )
        with pytest.raises(Conflict):
            service().revoke_validation(actor=actor, validation_id=info.sysid, expected_revision=info.revision + 5)
        service().revoke_validation(actor=actor, validation_id=info.sysid, expected_revision=info.revision)
        with pytest.raises(NotFound):
            service().revoke_validation(actor=actor, validation_id=info.sysid, expected_revision=info.revision)
    with clinic.as_user(clinic.a.nutritionist) as actor:
        assert _item(actor).validation is None
    with clinic.as_user(clinic.a.admin):
        row = ReferenceValidation.all_objects.get(pk=info.sysid)
    assert row.revoked_at is not None and row.revoked_by_id == clinic.a.admin.pk and row.deleted_at is None
    with clinic.as_user(clinic.a.admin) as actor:
        again = service().validate(
            actor=actor, kind=item.kind, code=item.code, version=item.version, fingerprint=item.fingerprint
        )
        assert again.sysid != info.sysid


def test_another_organization_does_not_see_the_validation(ready):
    clinic = ready
    setup_workspace(clinic, clinic.b)
    _professional_admin(clinic, "crn")
    with clinic.as_user(clinic.a.admin) as actor:
        item = _item(actor)
        service().validate(
            actor=actor, kind=item.kind, code=item.code, version=item.version, fingerprint=item.fingerprint
        )
    with clinic.as_user(clinic.b.nutritionist, clinic.org_b) as actor:
        assert service().validation_status(actor=actor).get("formula", item.code, item.version) is None
        assert _item(actor).validation is None


def test_the_validation_page(ready):
    clinic = ready
    address = reverse("med_nutrition:settings_validation", args=(clinic.a.pk,))

    def client_for(user):
        client = Client()
        client.force_login(user)
        return client

    assert client_for(clinic.a.reception).get(address).status_code == 403
    page = client_for(clinic.a.admin).get(address)
    assert page.status_code == 200 and not page.context["configure"]
    assert "Não validado pela clínica".encode() in page.content
    item = next(row for group in page.context["groups"] for row in group["items"] if row.code == "dri")
    data = {
        "action": "validate",
        "kind": item.kind,
        "code": item.code,
        "version": item.version,
        "fingerprint": item.fingerprint,
    }
    assert client_for(clinic.a.admin).post(address, data).status_code == 403
    _professional_admin(clinic, "crn")
    assert client_for(clinic.a.admin).post(address, data).status_code == 302
    # It opens on what is missing, without the item just validated; "Todos" shows who validated it.
    page = client_for(clinic.a.admin).get(address)
    assert not [row for group in page.context["groups"] for row in group["items"] if row.validation]
    page = client_for(clinic.a.admin).get(address + "?show=all")
    assert page.context["validated"] == 1
    assert "Validado pela clínica".encode() in page.content and b"Dra. Admin" in page.content
    validated = next(row for group in page.context["groups"] for row in group["items"] if row.code == "dri")
    revoke = {
        "action": "revoke",
        "validation_id": str(validated.validation.sysid),
        "revision": validated.validation.revision,
    }
    done = client_for(clinic.a.admin).post(address, revoke, follow=True)
    assert [str(message) for message in done.context["messages"]] == ["Validação revogada."]
    assert done.context["validated"] == 0
