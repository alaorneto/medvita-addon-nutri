"""The patient's nutrition status (#69): one read with filter and limit in the database, the same SQL statements
for a patient with one chart and two assessments and for one with five charts and twelve, and the same
conjunction of access as every clinical read."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from skeleton.service_api import Forbidden, NotFound, Unavailable

from .. import slots
from ..service_api import AssessmentService, NutritionService, PregnancyInput, PregnancyService
from .helpers import patient_with_chart, setup_workspace


def _finalized(actor, chart_id, weight):
    service = AssessmentService()
    draft = service.start(actor=actor, chart_id=chart_id, idempotency_key=f"{chart_id}-{weight}")
    info = service.set_measures(
        actor=actor,
        assessment_id=draft.header.sysid,
        measures=(("weight_kg", Decimal(weight)), ("height_cm", Decimal(165))),
        expected_revision=draft.header.revision,
    )
    service.finalize(actor=actor, assessment_id=draft.header.sysid, expected_revision=info.header.revision)


def _pregnant(actor, chart_id):
    PregnancyService().start(
        actor=actor,
        chart_id=chart_id,
        data=PregnancyInput(Decimal(60), Decimal(165), lmp_date=date.today() - timedelta(days=70)),
        idempotency_key=f"pregnancy-{chart_id}",
    )


@pytest.fixture
def patients(clinic):
    """``small``: one chart, two finalized assessments; ``large``: five charts, twelve finalized assessments and a
    draft; both pregnant (the pregnancy of ``large`` in its last chart)."""
    from applications.med_records.service_api import RecordsService

    side = clinic.a
    setup_workspace(clinic)
    small, chart = patient_with_chart(clinic, birth_date=date(1990, 1, 1), sex="female")
    large, first = patient_with_chart(clinic, birth_date=date(1991, 1, 1), sex="female")
    with clinic.as_user(side.admin) as admin:
        archives = [
            RecordsService()
            .create_archive(
                actor=admin,
                name=f"Arquivo {number}",
                writer_group_ids=(side.groups["professionals"],),
                idempotency_key=f"archive-{number}",
            )
            .sysid
            for number in range(4)
        ]
    with clinic.as_user(side.nutritionist) as actor:
        for weight in (60, 61):
            _finalized(actor, chart.sysid, weight)
        _pregnant(actor, chart.sysid)
        charts = [first.sysid] + [
            RecordsService().open_chart(actor=actor, patient_id=large.sysid, archive_id=archive_id).sysid
            for archive_id in archives
        ]
        for number in range(12):
            _finalized(actor, charts[number % 5], 70 + number)
        AssessmentService().start(actor=actor, chart_id=charts[0], idempotency_key="draft")
        _pregnant(actor, charts[-1])
    return small.sysid, large.sysid


def _statements(clinic, function, patient_id):
    """The statements of the second call (the first one wrote the trail's lines), and its result."""
    with clinic.as_user(clinic.a.nutritionist) as actor:
        function(request=None, actor=actor, patient_id=patient_id)
        with CaptureQueriesContext(connection) as captured:
            result = function(request=None, actor=actor, patient_id=patient_id)
    return len(captured.captured_queries), result


def test_the_header_and_the_panel_cost_the_same_with_one_chart_or_five(clinic, patients, subtests):
    small, large = patients
    for contribution in (slots._status, slots._latest):
        with subtests.test(contribution=contribution.__name__):
            few, shown_few = _statements(clinic, contribution, small)
            many, shown_many = _statements(clinic, contribution, large)
            assert shown_few and shown_many
            assert few == many, (few, many)


def test_the_status_is_the_newest_finalized_the_pregnancy_and_no_plan(clinic, patients):
    _small, large = patients
    with clinic.as_user(clinic.a.nutritionist) as actor:
        status = NutritionService().patient_status(actor=actor, patient_id=large)
    assert [item.weight_kg for item in status.assessments] == [Decimal(weight) for weight in (81, 80, 79, 78, 77)]
    assert {item.status for item in status.assessments} == {"final"}
    assert status.pregnancy is not None and status.pregnancy.gestational_days == 70
    assert status.plan is None


def test_who_reads_the_status(clinic, patients, subtests):
    small, _large = patients
    service = NutritionService()
    for role in ("nutritionist", "nutrologist", "doctor", "admin"):
        with subtests.test(role=role), clinic.as_user(getattr(clinic.a, role)) as actor:
            assert len(service.patient_status(actor=actor, patient_id=small).assessments) == 2
    for role in ("reception", "finance"):
        with subtests.test(role=role), clinic.as_user(getattr(clinic.a, role)) as actor, pytest.raises(NotFound):
            service.patient_status(actor=actor, patient_id=small)
        with subtests.test(role=role, contribution="header"), clinic.as_user(getattr(clinic.a, role)) as actor:
            with pytest.raises(NotFound):
                slots._status(request=None, actor=actor, patient_id=small)
    with subtests.test(role="nutritionist, chart of another archive"):
        solo_patient, solo_chart = patient_with_chart(clinic, archive="solo", birth_date=date(1992, 1, 1), sex="female")
        with clinic.as_user(clinic.a.solo) as actor:
            _finalized(actor, solo_chart.sysid, 55)
        with clinic.as_user(clinic.a.nutritionist) as actor:
            assert service.patient_status(actor=actor, patient_id=solo_patient.sysid).assessments == ()
    with subtests.test(role="organization B"):
        setup_workspace(clinic, clinic.b)
        with clinic.as_user(clinic.b.nutritionist, clinic.org_b) as actor:
            status = service.patient_status(actor=actor, patient_id=small)
        assert (status.assessments, status.pregnancy, status.plan) == ((), None, None)
    with subtests.test(role="another actor"), clinic.as_user(clinic.a.nutritionist), pytest.raises(Forbidden):
        service.patient_status(actor=clinic.a.doctor, patient_id=small)
    with subtests.test(role="app disabled"), clinic.app_disabled("med_nutrition"):
        with clinic.as_user(clinic.a.nutritionist) as actor, pytest.raises(Unavailable):
            service.patient_status(actor=actor, patient_id=small)
