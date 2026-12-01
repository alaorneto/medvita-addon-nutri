"""The conjunction of access of the clinical nutrition app (plan, section 7; AGENTS.md of the root).

Two guarantees:

- no module of ``med_nutrition`` calls ``authorized_queryset`` except ``policies.py`` (parsed with ``ast``);
- every method of ``NutritionService`` with a chart as target denies in the three incomplete cases:
  workspace without the chart, chart without the workspace, neither. A new method with a parameter
  this test cannot fill fails the test until the sample below learns it.
"""

from __future__ import annotations

import ast
import inspect
from pathlib import Path

import pytest

from skeleton.service_api import NotFound

ROOT = Path(__file__).resolve().parents[1] / "med_nutrition"


def _calls(path: Path, name: str) -> list[int]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    lines = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            called = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            if called == name:
                lines.append(node.lineno)
    return lines


def test_authorized_queryset_only_in_policies():
    offenders = []
    for path in sorted(ROOT.rglob("*.py")):
        if "tests" in path.parts or "migrations" in path.parts or path.name == "policies.py":
            continue
        offenders += [f"{path.relative_to(ROOT.parent)}:{line}" for line in _calls(path, "authorized_queryset")]
    assert offenders == [], "use policies.clinical_queryset / workspace_queryset: " + ", ".join(offenders)


def _samples(chart_id):
    from applications.med_nutrition.service_api import ProfileInput

    return {"chart_id": chart_id, "data": ProfileInput(), "expected_revision": 1}


def _clinical_methods():
    from applications.med_nutrition.service_api import NutritionService

    for name, member in inspect.getmembers(NutritionService, inspect.isfunction):
        if name.startswith("_"):
            continue
        parameters = inspect.signature(member).parameters
        if "chart_id" in parameters:
            yield name, [item for item in parameters.values() if item.name not in ("self", "actor")]


def test_every_clinical_method_denies_the_incomplete_cases(clinic, subtests):
    from applications.med_nutrition.service_api import NutritionService
    from applications.med_nutrition.tests.helpers import patient_with_chart, save_profile, setup_workspace
    from skeleton.service_api.access import AccessService

    workspace = setup_workspace(clinic)
    _patient, chart = patient_with_chart(clinic)
    save_profile(clinic, clinic.a, clinic.a.nutritionist, chart.sysid)
    _solo_patient, solo_chart = patient_with_chart(clinic, archive="solo")
    # The finance group reads and writes the shared archive but not the workspace.
    with clinic.as_user(clinic.a.admin) as admin:
        for action in ("read", "update"):
            AccessService().grant_record_access(
                actor=admin,
                table_key="med_records.archive",
                record_id=clinic.a.shared_archive,
                action=action,
                group_id=clinic.a.groups["finance"],
            )
    del workspace
    cases = {
        "workspace without the chart": (clinic.a.nutritionist, solo_chart.sysid),
        "chart without the workspace": (clinic.a.finance, chart.sysid),
        "neither": (clinic.a.reception, chart.sysid),
    }
    methods = list(_clinical_methods())
    assert {name for name, _parameters in methods} >= {"profile", "update_profile"}
    for name, parameters in methods:
        for case, (user, chart_id) in cases.items():
            samples = _samples(chart_id)
            missing = [item.name for item in parameters if item.name not in samples and item.default is inspect._empty]
            assert not missing, f"{name}: teach this test a sample for {missing}"
            kwargs = {item.name: samples[item.name] for item in parameters if item.name in samples}
            with subtests.test(method=name, case=case), clinic.as_user(user) as actor:
                with pytest.raises(NotFound):
                    getattr(NutritionService(), name)(actor=actor, **kwargs)
