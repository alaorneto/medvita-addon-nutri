"""Fixtures shared by every test of the repository (the apps, the reference app and tests/).

``skeleton_db`` is the isolated PostgreSQL database of the core kit (``skeleton.testing.database``)
with two additions the distributed fixture does not have:

- each pytest-xdist worker uses a database of its own (``<base>_gwN_skeleton_test``), so the suite
  runs in parallel (``-n``);
- schema ``skeleton`` is migrated once per worker and then restored from a ``pg_dump`` of it before
  each test, instead of migrating for every test. Without ``pg_dump`` (or with
  ``MED_TEST_SCHEMA_TEMPLATE=0``) every test migrates, exactly as the core fixture does.

The barriers are the core's: ``disposable_database_pair()`` refuses a database that is not a
disposable ``*_skeleton_test`` one, migrations run as ``skeleton_owner`` and every assertion runs as
``skeleton_runtime``. Nothing here creates a database or a role. The fixture is the Medvita Core's (``conftest.py`` of
medvita-core at MEDVITA_CORE_REF): keep both in step when the core kit changes.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import warnings
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest

RUNTIME_ENV = "TEST_DATABASE_URL"
OWNER_ENV = "TEST_MIGRATION_DATABASE_URL"
SELECTED_ENV = "SKELETON_TEST_WORKER_DATABASE_SELECTED"
SUFFIX = "_skeleton_test"
PG_DUMP_ENV = "SKELETON_TEST_PG_DUMP"
TEMPLATE_ENV = "MED_TEST_SCHEMA_TEMPLATE"
_WORKER = re.compile(r"gw(0|[1-9][0-9]{0,2})")
_RESTRICT = re.compile(r"^\\(un)?restrict [A-Za-z0-9]+$")
_CREATE_SCHEMA = "CREATE SCHEMA skeleton;"
# A newer pg_dump than the server writes settings the server does not know; they only tune the restore.
_NEWER_CLIENT_SETTINGS = ("SET transaction_timeout = 0;",)


def _worker_url(url: str, worker: str) -> str:
    parts = urlsplit(url)
    database = parts.path[1:]
    if not database.endswith(SUFFIX) or database == SUFFIX:
        raise RuntimeError(f"The test database name must end with {SUFFIX}.")
    return parts._replace(path=f"/{database[: -len(SUFFIX)]}_{worker}{SUFFIX}").geturl()


def _select_worker_database() -> None:
    """Point this pytest-xdist worker at its own database (gw3 -> <base>_gw3_skeleton_test)."""
    worker = os.environ.get("PYTEST_XDIST_WORKER")
    if not worker or os.environ.get(SELECTED_ENV) == worker:
        return
    if not _WORKER.fullmatch(worker):
        raise RuntimeError(f"Unexpected parallel worker id {worker!r}.")
    for name in (RUNTIME_ENV, OWNER_ENV):
        if os.environ.get(name):
            os.environ[name] = _worker_url(os.environ[name], worker)
    os.environ[SELECTED_ENV] = worker


_select_worker_database()


def _postgres_config(dsn: str) -> dict[str, Any]:
    import environ

    config: dict[str, Any] = environ.Env.db_url_config(dsn)
    config["OPTIONS"] = {"options": "-c search_path=skeleton,public"}
    return config


def _configure(config: dict[str, Any]) -> None:
    from django.conf import settings
    from django.db import connections
    from django.db.utils import ConnectionHandler

    connections.close_all()
    normalized = ConnectionHandler({"default": config}).settings["default"]
    settings.DATABASES["default"] = normalized
    connections.databases["default"] = normalized
    connections["default"].settings_dict = normalized


def _owner_connection(pair: Any) -> Any:
    import psycopg

    connection = psycopg.connect(pair.owner, autocommit=True)
    identity = connection.execute("SELECT current_database(), current_user").fetchone()
    role = connection.execute(
        "SELECT rolsuper, rolcreatedb, rolcreaterole FROM pg_roles WHERE rolname=current_user"
    ).fetchone()
    if identity != (pair.database, "skeleton_owner") or role is None or any(role):
        connection.close()
        raise RuntimeError("The migration connection is not the unprivileged owner of the test database.")
    return connection


def _migrate(pair: Any) -> None:
    from django.contrib.contenttypes.models import ContentType
    from django.core.management import call_command
    from django.db import connections

    from skeleton.testing.database import reset_schema

    reset_schema(pair)
    _configure(_postgres_config(pair.owner))
    call_command("migrate", verbosity=0, interactive=False)
    connections.close_all()
    ContentType.objects.clear_cache()


def _dump(pair: Any) -> str | None:
    """Plain SQL of the migrated schema skeleton, or None when pg_dump is not available."""
    from psycopg.conninfo import conninfo_to_dict, make_conninfo

    executable = shutil.which(os.environ.get(PG_DUMP_ENV, "pg_dump"))
    if executable is None:
        return None
    params = conninfo_to_dict(pair.owner)
    password = params.pop("password", None)
    environment = {key: value for key, value in os.environ.items() if key != "PGPASSWORD"}
    if password is not None:
        environment["PGPASSWORD"] = password
    argv = [
        executable,
        "--dbname",
        make_conninfo(**params),
        "--schema=skeleton",
        "--format=plain",
        "--column-inserts",
        "--rows-per-insert=500",
        "--no-password",
    ]
    result = subprocess.run(argv, env=environment, capture_output=True, text=True, encoding="utf-8", check=False)  # noqa: S603
    if result.returncode != 0:
        warnings.warn(f"pg_dump failed, every test migrates: {result.stderr.strip()[:200]}", stacklevel=1)
        return None
    lines = [
        line for line in result.stdout.splitlines() if not _RESTRICT.match(line) and line not in _NEWER_CLIENT_SETTINGS
    ]
    if any(line.startswith("\\") for line in lines) or lines.count(_CREATE_SCHEMA) != 1:
        warnings.warn("Unexpected pg_dump output, every test migrates.", stacklevel=1)
        return None
    lines.remove(_CREATE_SCHEMA)
    return "\n".join(lines) + "\n"


def _restore(pair: Any, template: str) -> None:
    with _owner_connection(pair) as connection, connection.transaction():
        connection.execute("SET LOCAL synchronous_commit = off")
        connection.execute("DROP SCHEMA IF EXISTS skeleton CASCADE")
        connection.execute("CREATE SCHEMA skeleton AUTHORIZATION skeleton_owner")
        connection.execute("REVOKE ALL ON SCHEMA skeleton FROM PUBLIC")
        connection.execute("GRANT USAGE ON SCHEMA skeleton TO skeleton_runtime, skeleton_audit_writer")
        # Audit functions belong to skeleton_audit_writer: the ownership transfer needs CREATE briefly.
        connection.execute("GRANT CREATE ON SCHEMA skeleton TO skeleton_audit_writer")
        connection.execute(template)
        connection.execute("REVOKE CREATE ON SCHEMA skeleton FROM skeleton_audit_writer")


def _pair() -> Any:
    from skeleton.testing.database import disposable_database_pair

    try:
        return disposable_database_pair()
    except RuntimeError as exc:
        raise pytest.UsageError(str(exc)) from exc


@pytest.fixture(scope="session")
def _schema_template(django_db_blocker: Any) -> str | None:
    if os.environ.get(TEMPLATE_ENV, "1") == "0":
        return None
    with django_db_blocker.unblock():
        pair = _pair()
        _migrate(pair)
        return _dump(pair)


@pytest.fixture
def skeleton_db(_schema_template: str | None, tmp_path: Path, django_db_blocker: Any) -> Iterator[None]:
    """Per-test database: schema skeleton as freshly migrated, assertions as skeleton_runtime."""
    from django.contrib.contenttypes.models import ContentType
    from django.db import connections
    from django.test import override_settings

    original = connections["default"].settings_dict.copy()
    with django_db_blocker.unblock():
        pair = _pair()
        if _schema_template is None:
            _migrate(pair)
        else:
            connections.close_all()
            _restore(pair, _schema_template)
            ContentType.objects.clear_cache()
        _configure(_postgres_config(pair.runtime))
        try:
            # A locmem cache per test: never share a configured cache or rate limits between tests.
            with override_settings(
                CACHES={
                    "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": str(tmp_path)}
                }
            ):
                yield
        finally:
            connections.close_all()
            _configure(original)


@pytest.fixture
def clinic(skeleton_db: None) -> Any:
    """Organizations A and B with the Medvita Core apps set up and the nutrition team in each.

    People of each side: ``admin`` (owner), ``reception``, ``doctor`` (physician, CRM), ``finance``,
    ``nutrologist`` (CRM), ``nutritionist`` (CRN) and ``solo`` (CRN, with a personal clinical
    archive of her own). The patient registry, the practice with a professional record for each
    clinical person, the shared clinical archive (written by the professionals' group) and the
    personal archive of ``solo`` are created through the public services of the Core apps.
    See ``tests/support.py``.
    """
    from tests.support import build_clinic

    return build_clinic()


def _set_enabled_in_dependency_order(app_label: str, admin: Any, *, enabled: bool) -> None:
    """The core kit's ``_set_enabled`` with the other apps switched in dependency order.

    Two gaps of the kit, still in the core v0.29.0, both about the apps it switches along with ``app_label``:

    - Off: it disables the dependents in alphabetical order, so ``med_foods`` comes before
      ``med_nutrition``, which depends on it, and the activation service refuses; and a required
      member of a suite goes off with its whole suite, whose other members have dependents of their
      own (``med_foods`` of ``med_patients`` when ``med_records`` goes off). The dependents outside
      any suite, of the app or of every member of its suite, go off here by dependency (an app before
      the ones it requires).
    - On: it enables each required app on its own, and a required member of a suite (the apps of
      the Medvita Core) is only switched with its whole suite. Each such app goes to the kit, which
      switches the suite; the others are enabled here, an app after the ones it requires.

    The app itself always ends in the kit (a suite member with its suite); libraries are the kit's
    alone. Remove it once the core does both itself.
    """
    from skeleton.system.app_registry import (
        dependent_app_labels,
        is_library,
        required_app_labels,
        suite_member_labels,
        suite_of,
    )
    from skeleton.system.applications import application_state, configure_application

    if is_library(app_label):
        return _KIT_SET_ENABLED(app_label, admin, enabled=enabled)
    if enabled:
        required = sorted(required_app_labels(app_label), key=lambda label: (len(required_app_labels(label)), label))
        for label in required:
            if suite_of(label) is not None or is_library(label):
                _KIT_SET_ENABLED(label, admin, enabled=True)
                continue
            state = application_state(label)
            if not state["enabled"]:
                configure_application(
                    label, user=admin, enabled=True, configuration=state["configuration"], revision=state["revision"]
                )
        if suite_of(app_label) is not None:
            return _KIT_SET_ENABLED(app_label, admin, enabled=True)
        state = application_state(app_label)
        if not state["enabled"]:
            configure_application(
                app_label, user=admin, enabled=True, configuration=state["configuration"], revision=state["revision"]
            )
        return None

    suite = suite_of(app_label)
    switched = [app_label, *(suite_member_labels(suite).values() if suite is not None else ())]
    found = frozenset(label for member in switched for label in dependent_app_labels(member) if suite_of(label) is None)
    # The more of them an app requires, the further out it is: switch those off first.
    dependents = sorted(found, key=lambda label: (-len(found & set(required_app_labels(label))), label))
    for label in dependents:
        state = application_state(label)
        if state["enabled"]:
            configure_application(
                label, user=admin, enabled=False, configuration=state["configuration"], revision=state["revision"]
            )
    return _KIT_SET_ENABLED(app_label, admin, enabled=False)


_KIT_SET_ENABLED = None


@pytest.fixture(autouse=True)
def _ordered_app_disabling(monkeypatch: Any) -> None:
    global _KIT_SET_ENABLED
    import skeleton.testing.service_api as kit

    if _KIT_SET_ENABLED is None:
        _KIT_SET_ENABLED = kit._set_enabled
    monkeypatch.setattr(kit, "_set_enabled", _set_enabled_in_dependency_order)
