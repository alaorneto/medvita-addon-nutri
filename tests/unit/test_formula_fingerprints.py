"""RN-06: a published formula version never changes; a fix is a new version (plan, section 9.1).

``tests/formula_fingerprints.json`` keeps the fingerprint of every published version and only gains
lines. With the environment ``FORMULA_FINGERPRINTS_ADD=1`` the test adds the new versions; an existing
line is never rewritten.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

FILE = Path(__file__).resolve().parents[1] / "formula_fingerprints.json"


def _current() -> dict[str, str]:
    import applications.med_nutrition.calc  # noqa: F401 - registers every formula
    from applications.med_nutrition.calc.registry import all_specs, fingerprint

    return {f"{spec.code}@{spec.version}": fingerprint(spec) for spec in all_specs()}


def test_published_versions_never_change():
    frozen = json.loads(FILE.read_text(encoding="utf-8"))
    current = _current()
    changed = sorted(key for key, value in frozen.items() if key in current and current[key] != value)
    assert not changed, f"Versão publicada alterada: {changed}. Não mude uma versão publicada; crie uma versão nova."
    missing = sorted(key for key in frozen if key not in current)
    assert not missing, f"Versão publicada removida: {missing}. Uma versão publicada nunca sai do registro."


def test_every_version_has_a_fingerprint():
    frozen = json.loads(FILE.read_text(encoding="utf-8"))
    current = _current()
    new = sorted(set(current) - set(frozen))
    if new and os.environ.get("FORMULA_FINGERPRINTS_ADD") == "1":
        frozen.update({key: current[key] for key in new})
        FILE.write_text(json.dumps(frozen, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
        pytest.skip(f"added {new}")
    assert not new, f"Versão sem impressão digital: {new}. Rode com FORMULA_FINGERPRINTS_ADD=1 para acrescentar."
