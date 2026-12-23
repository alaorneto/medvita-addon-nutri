"""What the nutritionist may prescribe and order: the package's list, the selection and the council scope."""

from __future__ import annotations

from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client
from django.urls import reverse

from skeleton.service_api import Conflict, Forbidden, InvalidInput

from ..catalog import CatalogError, read_scope_catalog
from ..service_api import NutritionService
from .helpers import load_scope_catalog, setup_workspace


def service():
    return NutritionService()


def test_the_package_list_parses_and_uses_the_core_lab_codes():
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "refdata" / "scope_catalog_v1.csv"
    rows = read_scope_catalog(path.read_text(encoding="utf-8").splitlines())
    kinds = {row.kind for row in rows}
    assert kinds == {"supplement_category", "product_type", "ingredient", "phytotherapic", "lab_marker", "lab_panel"}
    core = (
        Path(__file__).resolve().parents[2] / "var" / "medvita-core" / "med_records" / "refdata" / "lab_catalog_v1.csv"
    )
    if core.is_file():
        codes = {
            line.split(";")[1]
            for line in core.read_text(encoding="utf-8").splitlines()
            if line.startswith(("marker;", "panel;"))
        }
        assert {row.code for row in rows if row.kind in ("lab_marker", "lab_panel")} <= codes


@pytest.mark.parametrize(
    ("lines", "message"),
    [
        (["kind;code"], "header"),
        (["kind;code;label;group;reference", "drug;x;X;;"], "unknown kind"),
        (["kind;code;label;group;reference", "ingredient;Bad Code;X;;"], "invalid code"),
        (["kind;code;label;group;reference", "ingredient;a;A;;", "ingredient;a;B;;"], "repeated"),
    ],
)
def test_an_invalid_list_names_the_problem(lines, message):
    with pytest.raises(CatalogError, match=message):
        read_scope_catalog(lines)


def test_load_scope_catalog(skeleton_db):
    from skeleton.testing.applications import open_app

    from ..models import ScopeCatalogItem

    for label in ("med_patients", "med_scheduling", "med_records", "med_finance", "med_foods", "med_nutrition"):
        open_app(label)
    out = StringIO()
    call_command("load_scope_catalog", "--version", "v1", stdout=out)
    assert "nothing was written" in out.getvalue() and not ScopeCatalogItem.objects.exists()
    load_scope_catalog()
    assert ScopeCatalogItem.objects.filter(is_current=True).count() == 92
    load_scope_catalog()
    assert ScopeCatalogItem.objects.count() == 92


def _crn_admin(clinic):
    """The administrator gets an active CRN professional record: a nutritionist with ``apps.manage``."""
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


@pytest.fixture
def scoped(clinic):
    load_scope_catalog()
    setup_workspace(clinic)
    return clinic


def test_council_scope_by_council(scoped, subtests):
    clinic = scoped
    with subtests.test("crm"), clinic.as_user(clinic.a.doctor) as actor:
        scope = service().my_scope(actor=actor)
        assert scope.council == "crm" and scope.injectables and scope.allows("ingredient", "iron")
    with subtests.test("crn without selection"), clinic.as_user(clinic.a.nutritionist) as actor:
        scope = service().my_scope(actor=actor)
        assert scope.council == "crn" and scope.active and scope.empty and not scope.injectables
    with subtests.test("no professional record"), clinic.as_user(clinic.a.reception) as actor:
        scope = service().my_scope(actor=actor)
        assert not scope.active and scope.empty
    with subtests.test("another council"):
        from applications.med_scheduling.service_api import SchedulingService

        with clinic.as_user(clinic.a.admin) as admin:
            SchedulingService().register_professional(
                actor=admin,
                display_name="Psi",
                council="crp",
                membership_user_id=clinic.a.finance.pk,
                idempotency_key="crp",
            )
        with clinic.as_user(clinic.a.finance) as actor:
            scope = service().my_scope(actor=actor)
            assert scope.council == "crp" and scope.empty
    with subtests.test("inactive record"):
        from applications.med_scheduling.service_api import SchedulingService

        with clinic.as_user(clinic.a.admin) as admin:
            record = SchedulingService().professional(actor=admin, professional_id=clinic.a.professionals["solo"])
            SchedulingService().set_professional_active(
                actor=admin, professional_id=record.sysid, active=False, expected_revision=record.revision
            )
        with clinic.as_user(clinic.a.solo) as actor:
            assert service().my_scope(actor=actor).empty


def test_who_configures_the_selection(scoped):
    clinic = scoped
    with clinic.as_user(clinic.a.admin) as admin:
        assert not service().can_configure_scope(actor=admin)  # apps.manage without CRN
        token = service().scope_version(actor=admin).token
        with pytest.raises(Forbidden):
            service().set_scope(actor=admin, enabled=(("ingredient", "iron"),), expected_token=token)
    with clinic.as_user(clinic.a.nutritionist) as actor:
        assert not service().can_configure_scope(actor=actor)  # CRN without apps.manage
        with pytest.raises(Forbidden):
            service().set_scope(actor=actor, enabled=(), expected_token=token)
    _crn_admin(clinic)
    with clinic.as_user(clinic.a.admin) as admin:
        assert service().can_configure_scope(actor=admin)
        version = service().set_scope(
            actor=admin,
            enabled=(("ingredient", "iron"), ("lab_panel", "anemia")),
            expected_token=token,
            note="Revisão inicial",
        )
        assert version.enabled_count == 2 and version.decided_by_council_label
        with pytest.raises(Conflict):
            service().set_scope(actor=admin, enabled=(), expected_token=token)
        with pytest.raises(InvalidInput):
            service().set_scope(actor=admin, enabled=(("ingredient", "unobtainium"),), expected_token=version.token)
        items = {(item.kind, item.code): item.enabled for item in service().scope_items(actor=admin)}
        assert items[("ingredient", "iron")] and not items[("ingredient", "zinc")]
    with clinic.as_user(clinic.a.nutritionist) as actor:
        scope = service().my_scope(actor=actor)
        assert scope.codes("ingredient") == ("iron",) and scope.codes("lab_panel") == ("anemia",)
        assert not scope.allows("ingredient", "zinc") and not scope.injectables
    with clinic.as_user(clinic.a.admin) as admin:
        again = service().set_scope(actor=admin, enabled=(("ingredient", "iron"),), expected_token=version.token)
        assert again.enabled_count == 1
    with clinic.as_user(clinic.a.nutritionist) as actor:
        assert service().my_scope(actor=actor).codes("lab_panel") == ()


def test_the_selection_page(scoped):
    clinic = scoped
    address = reverse("med_nutrition:settings_scope", args=(clinic.a.pk,))

    def client_for(user):
        client = Client()
        client.force_login(user)
        return client

    # The core guards the route of a configuration screen with apps.manage: a nutritionist without it
    # does not see the page at all, and neither does the reception.
    assert client_for(clinic.a.nutritionist).get(address).status_code == 403
    assert client_for(clinic.a.reception).get(address).status_code == 403
    # The administrator without CRN sees the list read-only, and the POST is refused without writing.
    page = client_for(clinic.a.admin).get(address)
    assert page.status_code == 200 and not page.context["configure"]
    assert b"disabled" in page.content and "Só um nutricionista com conselho ativo".encode() in page.content
    token = page.context["version"].token
    assert (
        client_for(clinic.a.nutritionist).post(address, {"token": token, "enabled": "ingredient:iron"}).status_code
        == 403
    )
    assert client_for(clinic.a.admin).post(address, {"token": token, "enabled": "ingredient:iron"}).status_code == 403
    with clinic.as_user(clinic.a.nutritionist) as actor:
        assert service().scope_version(actor=actor).enabled_count == 0
    _crn_admin(clinic)
    response = client_for(clinic.a.admin).post(
        address, {"token": token, "enabled": ["ingredient:iron", "lab_marker:ferritin"]}
    )
    assert response.status_code == 302
    with clinic.as_user(clinic.a.nutritionist) as actor:
        assert service().scope_version(actor=actor).enabled_count == 2
    admin = client_for(clinic.a.admin)
    overview = admin.get(reverse("med_nutrition:settings", args=(clinic.a.pk,)))
    assert "Lista do nutricionista" in [row["title"] for row in overview.context["done"]]
    # Searching hides what does not match and keeps every mark, saved or not; nothing is written.
    found = admin.post(
        address, {"q": "ferritina", "enabled": ["ingredient:zinc", "lab_marker:ferritin"], "action": "search"}
    )
    rows = {row["value"]: row for group in found.context["groups"] for row in group["rows"]}
    assert rows["lab_marker:ferritin"]["shown"] and not rows["ingredient:zinc"]["shown"]
    assert rows["ingredient:zinc"]["checked"] and not rows["ingredient:iron"]["checked"]
    with clinic.as_user(clinic.a.nutritionist) as actor:
        assert service().my_scope(actor=actor).codes("ingredient") == ("iron",)


def test_the_overview_says_what_is_missing(scoped):
    clinic = scoped
    _crn_admin(clinic)
    client = Client()
    client.force_login(clinic.a.admin)
    address = reverse("med_nutrition:settings", args=(clinic.a.pk,))
    page = client.get(address)
    missing = {str(row["title"]): row for row in page.context["pending"]}
    assert missing["Lista do nutricionista"]["action"]["label"] == "Definir lista"
    assert missing["Modelos de atendimento"]["badge"] == "optional"
    assert "Quem usa" in [row["title"] for row in page.context["done"]]
    client.force_login(clinic.a.nutritionist)
    assert client.get(address).status_code == 403  # a screen of the settings asks for apps.manage


def test_loading_a_different_list_under_the_same_version_is_refused(skeleton_db, tmp_path):
    from skeleton.testing.applications import open_app

    for label in ("med_patients", "med_scheduling", "med_records", "med_finance", "med_foods", "med_nutrition"):
        open_app(label)
    load_scope_catalog()
    other = tmp_path / "list.csv"
    other.write_text("kind;code;label;group;reference\ningredient;iron;Ferro;;\n", encoding="utf-8")
    with pytest.raises(CommandError, match="another content"):
        call_command("load_scope_catalog", str(other), "--version", "v1", "--confirm")
