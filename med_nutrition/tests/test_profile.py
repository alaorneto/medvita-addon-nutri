"""The workspace and the nutrition profile: setup, the conjunction of access, CAS and isolation."""

from __future__ import annotations

import pytest

from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound, Unavailable
from skeleton.testing.service_api import assert_service_contract

from ..service_api import NutritionService, ProfileInput
from .helpers import patient_with_chart, save_profile, setup_workspace


def service():
    return NutritionService()


def test_service_contract():
    assert_service_contract(NutritionService)


def test_setup_is_idempotent_and_only_for_the_administrator(clinic):
    workspace = setup_workspace(clinic)
    assert workspace.is_default and setup_workspace(clinic).sysid == workspace.sysid
    with clinic.as_user(clinic.a.admin) as admin, pytest.raises(Conflict) as error:
        service().setup(actor=admin, idempotency_key="other")
    assert error.value.code == "already_set_up"
    for person in (clinic.a.reception, clinic.a.nutritionist):
        with clinic.as_user(person) as actor, pytest.raises(Forbidden):
            service().setup(actor=actor, idempotency_key="workspace")


def test_profile_lifecycle_with_cas(clinic):
    setup_workspace(clinic)
    patient, chart = patient_with_chart(clinic)
    with clinic.as_user(clinic.a.nutritionist) as actor:
        assert service().profile(actor=actor, chart_id=chart.sysid) is None
        created = service().update_profile(
            actor=actor, chart_id=chart.sysid, data=ProfileInput("vegan", ("gluten", "lactose"), goal="Ganhar massa")
        )
        assert (created.patient_id, created.restrictions, created.revision) == (patient.sysid, ("gluten", "lactose"), 1)
        with pytest.raises(Conflict):
            service().update_profile(actor=actor, chart_id=chart.sysid, data=ProfileInput())
        changed = service().update_profile(
            actor=actor, chart_id=chart.sysid, data=ProfileInput("omnivore"), expected_revision=1
        )
        assert changed.dietary_pattern == "omnivore" and changed.revision == 2
        assert changed.last_entry_at >= created.last_entry_at
        with pytest.raises(Conflict) as stale:
            service().update_profile(actor=actor, chart_id=chart.sysid, data=ProfileInput("vegan"), expected_revision=1)
        assert stale.value.code == "stale_revision"
        for bad in (ProfileInput("carnivore"), ProfileInput(restrictions=("nuts",)), ProfileInput(goal="x" * 2001)):
            with pytest.raises(InvalidInput):
                service().update_profile(actor=actor, chart_id=chart.sysid, data=bad, expected_revision=2)


def test_who_reads_the_profile(clinic, subtests):
    setup_workspace(clinic)
    _patient, chart = patient_with_chart(clinic)
    save_profile(clinic, clinic.a, clinic.a.nutritionist, chart.sysid)
    _solo_patient, solo_chart = patient_with_chart(clinic, archive="solo")
    save_profile(clinic, clinic.a, clinic.a.solo, solo_chart.sysid)
    for role in ("nutritionist", "nutrologist", "doctor", "solo"):
        with subtests.test(role=role, chart="shared"), clinic.as_user(getattr(clinic.a, role)) as actor:
            assert service().profile(actor=actor, chart_id=chart.sysid) is not None
    # The administrator reads no chart without a grant of the record (medvita-core#218): no profile either.
    for role in ("reception", "finance", "admin"):
        with subtests.test(role=role), clinic.as_user(getattr(clinic.a, role)) as actor, pytest.raises(NotFound):
            service().profile(actor=actor, chart_id=chart.sysid)
    for role in ("nutritionist", "doctor"):
        with subtests.test(role=role, chart="solo"), clinic.as_user(getattr(clinic.a, role)) as actor:
            with pytest.raises(NotFound):
                service().profile(actor=actor, chart_id=solo_chart.sysid)
            with pytest.raises(NotFound):
                service().update_profile(
                    actor=actor, chart_id=solo_chart.sysid, data=ProfileInput(), expected_revision=1
                )
    with subtests.test(role="organization B"):
        setup_workspace(clinic, clinic.b)
        with clinic.as_user(clinic.b.nutritionist, clinic.org_b) as actor, pytest.raises(NotFound):
            service().profile(actor=actor, chart_id=chart.sysid)
    with subtests.test(role="app disabled"), clinic.app_disabled("med_nutrition"):
        with clinic.as_user(clinic.a.nutritionist) as actor, pytest.raises(Unavailable):
            service().profile(actor=actor, chart_id=chart.sysid)


def _grant(clinic, table_key, record_id, actions, group="finance"):
    from skeleton.service_api.access import AccessService

    with clinic.as_user(clinic.a.admin) as admin:
        for action in actions:
            AccessService().grant_record_access(
                actor=admin, table_key=table_key, record_id=record_id, action=action, group_id=clinic.a.groups[group]
            )


def test_a_read_only_chart_refuses_writes(clinic):
    workspace = setup_workspace(clinic)
    _patient, chart = patient_with_chart(clinic)
    _grant(clinic, "med_records.archive", clinic.a.shared_archive, ("read",))
    _grant(clinic, "med_nutrition.nutritionworkspace", workspace.sysid, ("read", "update"))
    with clinic.as_user(clinic.a.finance) as actor, pytest.raises(Forbidden) as refused:
        service().update_profile(actor=actor, chart_id=chart.sysid, data=ProfileInput())
    assert refused.value.code == "chart_read_only"


def test_a_read_only_workspace_refuses_writes(clinic):
    workspace = setup_workspace(clinic)
    _patient, chart = patient_with_chart(clinic)
    save_profile(clinic, clinic.a, clinic.a.nutritionist, chart.sysid)
    _grant(clinic, "med_records.archive", clinic.a.shared_archive, ("read", "update"))
    _grant(clinic, "med_nutrition.nutritionworkspace", workspace.sysid, ("read",))
    with clinic.as_user(clinic.a.finance) as actor:
        assert service().profile(actor=actor, chart_id=chart.sysid) is not None
        with pytest.raises(Forbidden):
            service().update_profile(actor=actor, chart_id=chart.sysid, data=ProfileInput(), expected_revision=1)
