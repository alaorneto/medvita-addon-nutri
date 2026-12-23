"""Who records nutrition (#104): the groups of the workspace, changed after the setup by who manages the access."""

from __future__ import annotations

import pytest
from django.urls import reverse

from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound

from ..service_api import NutritionService
from .helpers import setup_workspace
from .test_comparison import client_for


def test_the_groups_change_after_the_setup(clinic):
    service = NutritionService()
    with clinic.as_user(clinic.a.admin) as admin, pytest.raises(NotFound):
        service.access_groups(actor=admin)  # nothing set up yet
    setup_workspace(clinic)
    setup_workspace(clinic, clinic.b)
    professionals, reception = clinic.a.groups["professionals"], clinic.a.groups["reception"]
    with clinic.as_user(clinic.a.admin) as admin:
        assert service.access_groups(actor=admin) == (professionals,)
        with pytest.raises(Conflict):
            service.set_access_groups(actor=admin, group_ids=(reception,), expected_group_ids=(reception,))
        with pytest.raises(InvalidInput):
            service.set_access_groups(
                actor=admin,
                group_ids=(clinic.b.groups["professionals"],),
                expected_group_ids=(professionals,),
            )
    with clinic.as_user(clinic.a.nutritionist) as actor:
        assert service.workspace(actor=actor).writable
        for call in (
            lambda: service.access_groups(actor=actor),
            lambda: service.set_access_groups(actor=actor, group_ids=(), expected_group_ids=(professionals,)),
        ):
            with pytest.raises(Forbidden):
                call()
    with clinic.as_user(clinic.a.admin) as admin:
        changed = service.set_access_groups(actor=admin, group_ids=(reception,), expected_group_ids=(professionals,))
        assert changed == (reception,) == service.access_groups(actor=admin)
    # The group left out loses it at once; the other clinic keeps its own groups.
    with clinic.as_user(clinic.a.nutritionist) as actor, pytest.raises(NotFound):
        service.workspace(actor=actor)
    with clinic.as_user(clinic.b.admin, clinic.b.organization) as other:
        assert service.access_groups(actor=other) == (clinic.b.groups["professionals"],)


def test_the_access_page_sets_up_and_then_changes(clinic):
    address = reverse("med_nutrition:settings_access", args=(clinic.a.pk,))
    admin = client_for(clinic.a.admin)
    # Before the setup the menu leads to the settings, whose first step is the access.
    overview = admin.get(reverse("med_nutrition:home", args=(clinic.a.pk,)), follow=True)
    assert [str(row["title"]) for row in overview.context["pending"]][0] == "Quem usa"
    page = admin.get(address)
    professionals, reception = (str(clinic.a.groups[name]) for name in ("professionals", "reception"))
    assert professionals in page.context["form"]["member_groups"].value()
    assert admin.post(address, {"member_groups": [professionals]}).status_code == 302
    page = admin.get(address)
    assert page.context["shown"] == professionals and "deixa de ver a nutrição" in page.content.decode()
    stale = admin.post(address, {"member_groups": [reception], "shown": ""}, follow=True)
    assert stale.context["shown"] == professionals
    assert admin.post(address, {"member_groups": [professionals, reception], "shown": professionals}).status_code == 302
    assert set(admin.get(address).context["shown"].split()) == {professionals, reception}
    assert client_for(clinic.a.nutritionist).get(address).status_code == 403
