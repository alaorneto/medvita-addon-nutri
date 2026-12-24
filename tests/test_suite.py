"""The two apps are one suite of the core, ``io.medvita.nutri``: an organization has both or none (#116).

It crosses the apps and the core's activation, so it lives at the root. The index check at the end is
the one the CI rehearsal and the publishing run (``tools/check_index.py``).
"""

from __future__ import annotations

import copy
import json

import pytest
from django.core.exceptions import ValidationError

from tests.support import NUTRI_APPS
from tools.check_index import artifact_problems, suite_problems

SUITE_ID = "io.medvita.nutri"


def _enabled() -> dict[str, bool]:
    from skeleton.system.applications import application_state

    return {label: application_state(label)["enabled"] for label in NUTRI_APPS}


def test_the_organization_switches_the_whole_suite(clinic, subtests):
    from skeleton.service_api.suites import SuiteAdministrationService
    from skeleton.system.applications import application_state, configure_application

    service = SuiteAdministrationService()
    with clinic.as_user(clinic.a.admin) as admin:
        with subtests.test("one app alone is refused"):
            for label in NUTRI_APPS:
                state = application_state(label)
                with pytest.raises(ValidationError) as refusal:
                    configure_application(
                        label,
                        user=admin,
                        enabled=False,
                        configuration=state["configuration"],
                        revision=state["revision"],
                    )
                assert refusal.value.error_dict["enabled"][0].code == "suite_member"
            assert _enabled() == dict.fromkeys(NUTRI_APPS, True)
        for enabled in (False, True):
            with subtests.test("both apps together", enabled=enabled):
                current = service.suite(actor=admin, suite_id=SUITE_ID)
                after = service.configure(
                    actor=admin, suite_id=SUITE_ID, enabled=enabled, expected_revision=current.revision
                )
                assert after.enabled is enabled
                assert _enabled() == dict.fromkeys(NUTRI_APPS, enabled)


SUITE = {
    "suite_id": SUITE_ID,
    "version": "1.2.0",
    "members": {"required": ["io.medvita.foods", "io.medvita.nutrition"], "optional": []},
}
MEMBERS = {
    app_id: {"version": "1.2.0", "digest": digest, "optional": False}
    for app_id, digest in (("io.medvita.foods", "a"), ("io.medvita.nutrition", "b"))
}
CATALOG = {
    "catalog_version": 4,
    "entries": [
        # A version published before the suite, under its old file name, stays as an app.
        {"artifact": "v0.6.0/med_foods-0.6.0.skapp", "digest": "old"},
        {"artifact": "v1.2.0/io.medvita.foods-1.2.0.skapp", "digest": "a"},
        {"artifact": "v1.2.0/io.medvita.nutrition-1.2.0.skapp", "digest": "b"},
    ],
    "suites": [{"artifact": f"v1.2.0/{SUITE_ID}-1.2.0.sksuite", "version": "1.2.0", "members": MEMBERS}],
}


def _change(catalog: dict, path: tuple, value: object) -> dict:
    changed = copy.deepcopy(catalog)
    target = changed
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    return changed


def test_the_index_has_the_suite_of_the_tag():
    assert artifact_problems(CATALOG) == []
    assert suite_problems(CATALOG, SUITE, "v1.2.0") == []


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("catalog_version",), 2),
        (("suites",), []),
        (("suites", 0, "members"), {"io.medvita.foods": MEMBERS["io.medvita.foods"]}),
        (("suites", 0, "members", "io.medvita.foods", "digest"), "other"),
        (("suites", 0, "members", "io.medvita.foods", "version"), "1.1.0"),
        (("suites", 0, "members", "io.medvita.foods", "optional"), True),
    ],
)
def test_an_index_that_diverges_from_the_suite_is_refused(path, value):
    assert suite_problems(_change(CATALOG, path, value), SUITE, "v1.2.0")


def test_an_artifact_outside_its_release_is_refused():
    assert artifact_problems(_change(CATALOG, ("entries", 0, "artifact"), "med_foods-0.6.0.skapp"))


def test_every_app_of_the_repository_is_a_required_member():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    suite = json.loads((root / "suite.json").read_text(encoding="utf-8"))
    manifests = [json.loads((root / app / "manifest.json").read_text(encoding="utf-8")) for app in NUTRI_APPS]
    assert suite["suite_id"] == SUITE_ID
    assert suite["members"] == {"required": [manifest["app_id"] for manifest in manifests], "optional": []}
    assert {manifest["suite"] for manifest in manifests} == {SUITE_ID}
