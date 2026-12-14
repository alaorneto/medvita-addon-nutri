"""The chart's read trail for the clinical reads of the app (NGS2, RNF-07; alaorneto/medvita-core#183).

Every page and slot contribution that shows clinical content calls ``record`` **after** authorizing
the read through ``policies.py``: the Core writes the app, the table, the ``sysid``, the action and
the origin (``via``), never the content. A read the conjunction denies never reaches here, so it
never writes a line. The Core keeps one line per person, action, target and origin in 5 minutes,
whatever the ``via``: a second call for the same target in the same request would write nothing and
still cost the Core's check, so it is answered here (``request_memo``) without reaching the Core.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

APP_LABEL = "med_nutrition"


def record(actor: Any, *, chart_id: UUID, table: str, target_id: UUID, via: str, action: str = "read") -> None:
    from applications.med_records.service_api import RecordsService
    from skeleton.service_api import request_memo

    def write() -> bool:
        RecordsService().record_read(
            actor=actor,
            chart_id=chart_id,
            target_app=APP_LABEL,
            target_table=f"{APP_LABEL}.{table}",
            target_id=target_id,
            action=action,
            via=via,
        )
        return True

    request_memo("med_nutrition.trail", (chart_id, table, target_id, action), write)
