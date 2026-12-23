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

from .. import comparison, slots
from ..service_api import AssessmentService, NutritionService, PlanService, PregnancyInput, PregnancyService
from .helpers import admin_trail, clinic_day, patient_with_chart, setup_workspace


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


def _free_plan(actor, chart_id, starts_on, ends_on):
    service = PlanService()
    plan = service.draft(
        actor=actor,
        chart_id=chart_id,
        kind="free",
        starts_on=starts_on,
        ends_on=ends_on,
        idempotency_key=f"plan-{starts_on}-{ends_on}",
    )
    plan = service.add_meal(
        actor=actor,
        plan_id=plan.header.sysid,
        label="Almoço",
        free_text="Arroz e feijão",
        expected_revision=plan.header.revision,
    )
    service.finalize(actor=actor, plan_id=plan.header.sysid, expected_revision=plan.header.revision)


def _pregnant(actor, chart_id):
    PregnancyService().start(
        actor=actor,
        chart_id=chart_id,
        data=PregnancyInput(Decimal(60), Decimal(165), lmp_date=clinic_day() - timedelta(days=70)),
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
    for role in ("nutritionist", "nutrologist", "doctor"):
        with subtests.test(role=role), clinic.as_user(getattr(clinic.a, role)) as actor:
            assert len(service.patient_status(actor=actor, patient_id=small).assessments) == 2
    with subtests.test(role="admin"), clinic.as_user(clinic.a.admin) as actor:
        # The administrator reads the workspace but no chart without a grant (medvita-core#218): the empty status.
        status = service.patient_status(actor=actor, patient_id=small)
        assert (status.assessments, status.pregnancy, status.plan) == ((), None, None)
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


def _nutrition_statements(captured) -> list[str]:
    return [query["sql"] for query in captured.captured_queries if "med_nutrition_" in query["sql"]]


def test_the_status_is_read_once_per_request_and_again_after_a_write(clinic, patients):
    """Within one request (here the unit of work of ``as_user``) the second call reads no nutrition table; a record
    written in between makes the next call read again, and the memo never crosses to another person."""
    small, _large = patients
    service = NutritionService()
    with clinic.as_user(clinic.a.nutritionist) as actor:
        first = service.patient_status(actor=actor, patient_id=small)
        with CaptureQueriesContext(connection) as captured:
            again = service.patient_status(actor=actor, patient_id=str(small))
        assert again == first and _nutrition_statements(captured) == []
        _finalized(actor, first.assessments[0].chart_id, 62)
        with CaptureQueriesContext(connection) as captured:
            after = service.patient_status(actor=actor, patient_id=small)
        assert _nutrition_statements(captured) and len(after.assessments) == 3
    with clinic.as_user(clinic.a.reception) as actor, pytest.raises(NotFound):
        service.patient_status(actor=actor, patient_id=small)


def test_the_summary_panel_is_deferred(clinic):
    (panel,) = [item for item in slots.contributions() if item.name == "med_nutrition.latest_panel"]
    (header,) = [item for item in slots.contributions() if item.name == "med_nutrition.status"]
    assert panel.deferred and not header.deferred


def test_the_patient_page_records_one_read_and_shows_no_panel_in_its_first_response(clinic, patients):
    from django.test import Client
    from django.urls import reverse

    small, _large = patients
    url = reverse("med_patients:detail", args=(clinic.org_a.pk, small))
    client = Client()
    client.force_login(clinic.a.nutritionist)
    response = client.get(url)
    assert response.status_code == 200
    assert b"Ver na aba Nutri" not in response.content  # the panel comes in a request of its own
    with clinic.as_user(clinic.a.nutritionist) as actor:
        status = NutritionService().patient_status(actor=actor, patient_id=small)
    rows = [row for row in admin_trail(clinic, status.assessments[0].chart_id) if row.target_app == "med_nutrition"]
    reads = [(row.via, row.target_table, row.target_id) for row in rows if row.actor_id == clinic.a.nutritionist.pk]
    assert sorted(reads) == sorted(
        [
            ("slot_med_nutrition_status", "med_nutrition.assessment", status.assessments[0].sysid),
            ("slot_med_nutrition_status", "med_nutrition.pregnancyfollowup", status.pregnancy.sysid),
        ]
    )


def test_who_does_not_read_nutrition_gets_no_highlight_and_no_read(clinic, patients):
    from django.test import Client
    from django.urls import reverse

    small, _large = patients
    client = Client()
    client.force_login(clinic.a.reception)
    response = client.get(reverse("med_patients:detail", args=(clinic.org_a.pk, small)))
    assert response.status_code == 200
    assert b"kg/m\xc2\xb2" not in response.content  # the BMI highlight of a reader of nutrition
    with clinic.as_user(clinic.a.nutritionist) as actor:
        chart_id = NutritionService().patient_status(actor=actor, patient_id=small).assessments[0].chart_id
    assert not [row for row in admin_trail(clinic, chart_id) if row.target_app == "med_nutrition"]


def _reads(captured, table):
    """The queries whose rows are of ``table``: a subquery over it inside another read does not count."""
    return [query for query in captured.captured_queries if f'FROM "{table}"' in _outer(query["sql"])]


def _outer(sql):
    depth, kept = 0, []
    for character in sql:
        depth += {"(": 1, ")": -1}.get(character, 0)
        if depth == 0:
            kept.append(character)
    return "".join(kept)


def test_the_tab_reads_each_list_once_and_the_highlight_shares_it(clinic, patients):
    """The list, the weighings and the header highlight of the patient's tab are the same rows (#112)."""
    from django.test import Client
    from django.urls import reverse

    small, large = patients
    client = Client()
    client.force_login(clinic.a.nutritionist)
    url = reverse("med_nutrition:patient_section", args=(clinic.org_a.pk, small))
    client.get(url)  # The first visit writes the trail, and a write ends what the request kept.
    with CaptureQueriesContext(connection) as captured:
        response = client.get(url)
    assert response.status_code == 200
    for table in ("assessment", "pregnancyfollowup", "mealplan", "nutritionworkspace"):
        reads = _reads(captured, f"med_nutrition_{table}")
        # The workspace has two: the row, and whether the person writes in it.
        assert len(reads) == (2 if table == "nutritionworkspace" else 1), (table, len(reads))
    # With several charts the tab shows one of them, and the highlight still reads them all.
    with clinic.as_user(clinic.a.nutritionist) as actor:
        status = NutritionService().patient_status(actor=actor, patient_id=large)
    page = client.get(reverse("med_nutrition:patient_section", args=(clinic.org_a.pk, large))).content.decode()
    assert comparison.number(status.assessments[0].weight_kg) in page and len(status.assessments) == 5


def test_the_kept_status_is_the_one_the_database_gives(clinic, patients):
    """Drafts, ended and future plans and more than five assessments: what the tab keeps is what would be read."""
    from ..service_api import _patient_status, keep_patient_status

    small, _large = patients
    service = NutritionService()
    today = clinic_day()
    with clinic.as_user(clinic.a.nutritionist) as actor:
        chart_id = service.patient_status(actor=actor, patient_id=small).assessments[0].chart_id
        for weight in (62, 63, 64, 65):
            _finalized(actor, chart_id, weight)
        AssessmentService().start(actor=actor, chart_id=chart_id, idempotency_key="newest-draft")
    ranges = ((-30, -1), (-20, 0), (5, 20), (None, None))
    for number, (start, end) in enumerate(ranges):
        with clinic.as_user(clinic.a.nutritionist) as actor:
            _free_plan(actor, chart_id, *(None if day is None else today + timedelta(days=day) for day in (start, end)))
        with clinic.as_user(clinic.a.nutritionist) as actor:
            expected = _patient_status(actor, small)
            keep_patient_status(
                actor=actor,
                patient_id=small,
                assessments=AssessmentService().assessments(actor=actor, chart_id=chart_id),
                pregnancy=PregnancyService().active(actor=actor, chart_id=chart_id),
                plans=PlanService().plans(actor=actor, chart_id=chart_id),
            )
            with CaptureQueriesContext(connection) as captured:
                kept = service.patient_status(actor=actor, patient_id=small)
        assert kept == expected and _nutrition_statements(captured) == []
        assert (kept.plan is None) == (number == 0) and len(kept.assessments) == 5
