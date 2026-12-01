"""The harness works: the reference app reaches the Medvita Core only through its service APIs."""

from __future__ import annotations

from datetime import date

import pytest

from applications.nutri_reference.service_api import ReferenceService
from skeleton.service_api import NotFound


def test_registers_a_patient_and_opens_the_chart(clinic):
    side = clinic.a
    service = ReferenceService()
    with clinic.as_user(side.nutritionist) as actor:
        patient = service.register_patient(
            actor=actor,
            full_name="Paciente Referência",
            birth_date=date(1990, 5, 1),
            sex="female",
            idempotency_key="p1",
        )
        again = service.register_patient(actor=actor, full_name="Paciente Referência", idempotency_key="p1")
        chart = service.open_chart(actor=actor, patient_id=patient, archive_id=side.shared_archive)
        assert again == patient
        assert service.open_chart(actor=actor, patient_id=patient, archive_id=side.shared_archive) == chart


def test_reads_the_council_of_the_professional_record(clinic, subtests):
    side = clinic.a
    expected = {
        "doctor": "crm",
        "nutrologist": "crm",
        "nutritionist": "crn",
        "solo": "crn",
    }
    for role, council in expected.items():
        with subtests.test(role=role), clinic.as_user(getattr(side, role)) as actor:
            info = ReferenceService().my_council(actor=actor)
            assert info is not None and info.council == council
            assert info.professional_id == side.professionals[role]
    with subtests.test(role="reception"), clinic.as_user(side.reception) as actor:
        assert ReferenceService().my_council(actor=actor) is None


def test_the_personal_archive_is_closed_to_the_other_professionals(clinic):
    side = clinic.a
    patient = clinic.new_patient(side, full_name="Paciente da Sol")
    chart = clinic.open_chart(side, side.solo, patient.sysid, archive_id=side.solo_archive)
    from applications.med_records.service_api import RecordsService

    with clinic.as_user(side.solo) as actor:
        assert RecordsService().chart(actor=actor, chart_id=chart.sysid).writable
    with clinic.as_user(side.nutritionist) as actor, pytest.raises(NotFound):
        RecordsService().chart(actor=actor, chart_id=chart.sysid)


def test_organization_b_does_not_see_a(clinic):
    patient = clinic.new_patient(clinic.a, full_name="Paciente A")
    with clinic.as_user(clinic.b.nutritionist, clinic.org_b) as actor, pytest.raises(NotFound):
        ReferenceService().open_chart(actor=actor, patient_id=patient.sysid, archive_id=clinic.b.shared_archive)
