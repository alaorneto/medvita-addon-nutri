"""Preparation shared by the tests of the clinical nutrition app, through the public services only."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any
from unittest import mock
from uuid import uuid4
from zoneinfo import ZoneInfo

from django.core.management import call_command

from ..service_api import NutritionService, ProfileInput

SP = ZoneInfo("America/Sao_Paulo")


def setup_workspace(clinic: Any, side: Any | None = None, *, groups: tuple[str, ...] = ("professionals",)) -> Any:
    side = side or clinic.a
    with clinic.as_user(side.admin, side.organization) as admin:
        return NutritionService().setup(
            actor=admin, member_group_ids=tuple(side.groups[key] for key in groups), idempotency_key="workspace"
        )


def load_scope_catalog() -> None:
    call_command("load_scope_catalog", "--version", "v1", "--confirm", verbosity=0)


def patient_with_chart(
    clinic: Any, side: Any | None = None, *, archive: str = "shared", user: Any = None, **values: Any
):
    """A patient registered by the reception and the chart opened in the shared (or ``solo``'s) archive."""
    side = side or clinic.a
    patient = clinic.new_patient(side, **values)
    archive_id = side.shared_archive if archive == "shared" else side.solo_archive
    opener = user or (side.nutritionist if archive == "shared" else side.solo)
    chart = clinic.open_chart(side, opener, patient.sysid, archive_id=archive_id)
    return patient, chart


def save_profile(clinic: Any, side: Any, user: Any, chart_id: Any, **values: Any) -> Any:
    values.setdefault("dietary_pattern", "vegetarian")
    values.setdefault("restrictions", ("lactose",))
    with clinic.as_user(user, side.organization) as actor:
        return NutritionService().update_profile(actor=actor, chart_id=chart_id, data=ProfileInput(**values))


def clinic_day() -> date:
    """Today on the clock of the test clinics (São Paulo, the default): the day the services take, which is not
    ``timezone.localdate()`` of the instance (UTC) after 21h there."""
    return datetime.now(SP).date()


def next_monday_at(hour: int) -> datetime:
    day = date.today() + timedelta(days=7)
    day += timedelta(days=(7 - day.weekday()) % 7)
    return datetime(day.year, day.month, day.day, hour, tzinfo=SP)


def arrived_appointment(clinic: Any, side: Any, patient_id: Any) -> Any:
    """An appointment of the nutritionist's schedule that arrived (the schedule made once per side)."""
    from applications.med_scheduling.service_api import AvailabilityRuleInput, SchedulingService

    scheduling = SchedulingService()
    with clinic.as_user(side.admin, side.organization) as admin:
        kind = scheduling.add_appointment_type(
            actor=admin, code="nutri", name="Consulta de nutrição", billing_code="N1", idempotency_key="kind-nutri"
        )
        schedule = scheduling.create_schedule(
            actor=admin,
            name="Agenda da nutrição",
            professional_id=side.professionals["nutritionist"],
            writer_group_ids=(side.groups["reception"], side.groups["professionals"]),
            writer_user_ids=(side.nutritionist.pk,),
            idempotency_key="schedule-nutri",
        )
    with clinic.as_user(side.reception, side.organization) as actor:
        if not scheduling.availability(actor=actor, schedule_id=schedule.sysid):
            scheduling.set_availability(
                actor=actor,
                schedule_id=schedule.sysid,
                rules=(AvailabilityRuleInput(0, 8 * 60, 12 * 60, date(2026, 1, 1)),),
                expected_revision=schedule.revision,
            )
        booked = scheduling.book(
            actor=actor,
            schedule_id=schedule.sysid,
            patient_id=patient_id,
            appointment_type_id=kind.sysid,
            starts_at=next_monday_at(9),
            fit_in=True,
            idempotency_key=uuid4().hex,
        )
        # The arrival is registered only on the day of the appointment (Medvita Core #205): the clock is Monday's.
        with mock.patch("django.utils.timezone.now", return_value=next_monday_at(8).replace(minute=50)):
            return scheduling.check_in(actor=actor, appointment_id=booked.sysid, expected_revision=booked.revision)


def admin_trail(clinic: Any, chart_id: Any, side: Any = None, **options: Any) -> Any:
    """The chart's read trail, as the organization's administrator reads it.

    Since the Medvita Core v0.6 (medvita-core#218) the administrator reads no chart, nor its trail,
    by her role: she grants herself the reading of the archives she manages, and the grant stays in
    the core's audit. ``options`` go to ``RecordsService.access_log`` (``page_size``...).
    """
    from applications.med_records.service_api import RecordsService
    from skeleton.service_api.access import AccessService

    side = side or clinic.a
    with clinic.as_user(side.admin, side.organization) as admin:
        for archive in RecordsService().managed_archives(actor=admin):
            AccessService().grant_record_access(
                actor=admin,
                table_key="med_records.archive",
                record_id=archive.sysid,
                action="read",
                membership_user_id=admin.pk,
            )
        return RecordsService().access_log(actor=admin, chart_id=chart_id, **options).items


def png_bytes() -> bytes:
    """A valid 1×1 PNG, made here (no file read): what a photograph of evolution looks like to the Core."""
    import struct
    import zlib

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00"))
        + chunk(b"IEND", b"")
    )
