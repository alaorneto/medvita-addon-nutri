"""The test database barrier of the harness: only a disposable ``*_skeleton_test`` database is accepted."""

from __future__ import annotations

from pathlib import Path

import pytest

from conftest import _worker_url


def test_a_database_outside_the_pattern_is_refused():
    with pytest.raises(RuntimeError, match="_skeleton_test"):
        _worker_url("postgres://skeleton_runtime:x@127.0.0.1:5432/medvita", "gw0")
    with pytest.raises(RuntimeError, match="_skeleton_test"):
        _worker_url("postgres://skeleton_runtime:x@127.0.0.1:5432/_skeleton_test", "gw0")


def test_each_worker_gets_its_own_database():
    url = _worker_url("postgres://skeleton_runtime:x@127.0.0.1:5432/local_skeleton_test", "gw3")
    assert url.endswith("/local_gw3_skeleton_test")


def test_the_core_kit_refuses_a_database_outside_the_pattern(monkeypatch):
    from skeleton.testing.database import disposable_database_pair

    monkeypatch.setenv("TEST_DATABASE_URL", "postgres://skeleton_runtime:x@127.0.0.1:5432/medvita")
    monkeypatch.setenv("TEST_MIGRATION_DATABASE_URL", "postgres://skeleton_owner:x@127.0.0.1:5432/medvita")
    with pytest.raises(RuntimeError):
        disposable_database_pair()


def test_the_template_cache_covers_the_medvita_core_the_apps_and_the_harness():
    """A change in any of them migrates again (#84): the key hashes every file of these sources."""
    from django.apps import apps

    import conftest

    sources = conftest.cache_sources()
    for label in ("med_records", "med_patients", "med_nutrition", "med_foods"):
        assert Path(apps.get_app_config(label).path) in sources, label
    assert conftest.ROOT / "conftest.py" in sources


def test_a_change_in_a_medvita_core_file_changes_the_cache_key(tmp_path):
    """Negative of the above: the key follows the files, wherever MEDVITA_CORE_DIR points."""
    from skeleton.testing.schema import template_cache_key

    core = tmp_path / "medvita-core" / "med_records"
    (core / "migrations").mkdir(parents=True)
    (core / "migrations" / "0001_initial.py").write_text("operations = []\n", encoding="utf-8")
    inputs = {"server_version": "160015", "pg_dump_version": "16.15", "installed_apps": [], "migration_modules": {}}

    def key() -> str:
        return template_cache_key(**inputs, sources=[core], environment={})

    before = key()
    (core / "migrations" / "0002_more.py").write_text("operations = []\n", encoding="utf-8")
    assert key() != before
