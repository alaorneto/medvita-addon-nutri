"""The test database barrier of the harness: only a disposable ``*_skeleton_test`` database is accepted."""

from __future__ import annotations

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
