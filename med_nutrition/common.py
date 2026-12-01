"""Small helpers shared by the modules of the clinical nutrition app (never imported by other apps)."""

from __future__ import annotations

import uuid
from typing import Any
from uuid import UUID

from django.utils.translation import gettext

from skeleton.service_api import Conflict, Forbidden, InvalidInput, as_uuid
from skeleton.tenancy.context import current_context

APP_LABEL = "med_nutrition"


def key(value: object, field: str = "idempotency_key") -> str:
    if not isinstance(value, str) or not 1 <= len(value) <= 200:
        raise InvalidInput({field: [gettext("Use uma chave de 1 a 200 caracteres.")]})
    return value


def revision(value: object) -> int:
    if type(value) is not int or value < 1:
        raise InvalidInput({"expected_revision": [gettext("Informe a revisão inteira do registro.")]})
    return value


def check_revision(record: Any, expected_revision: object) -> None:
    if record.revision != revision(expected_revision):
        raise Conflict("stale_revision")


def deterministic_id(kind: str, actor: Any, idempotency_key: str) -> UUID:
    organization = current_context().organization_id
    return uuid.uuid5(uuid.NAMESPACE_URL, f"med-nutrition:{kind}:{organization}:{actor.pk}:{idempotency_key}")


def group_ids(value: object, field: str, limit: int = 20) -> tuple[UUID, ...]:
    if not isinstance(value, tuple) or len(value) > limit:
        raise InvalidInput({field: [gettext("Informe até 20 grupos.")]})
    return tuple(dict.fromkeys(as_uuid(item, field=field) for item in value))


def require_access_manager(actor: Any) -> None:
    from skeleton.service_api.access import AccessService

    if "access.manage" not in AccessService().capabilities(actor=actor):
        raise Forbidden()


def apply_changes(record: Any, values: dict[str, Any]) -> set[str]:
    """Set the values that really change and save only them; return the changed names."""
    changed = {name for name, value in values.items() if getattr(record, name) != value}
    for name in changed:
        setattr(record, name, values[name])
    if changed:
        record.save(update_fields=changed)
    return changed
