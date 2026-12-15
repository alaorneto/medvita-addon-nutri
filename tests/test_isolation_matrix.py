"""The isolation matrix of the Nutri (#45): who reads each clinical record, in the shared archive and in a personal
one, in organization A and from organization B. Whoever may not read gets the same error as for a record that does
not exist (``NotFound``, with the same message), so a refusal tells nothing about existence."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from django.utils import timezone

from skeleton.service_api import NotFound


def _records(clinic, side, user, chart):
    """One record of each clinical kind of the Nutri in ``chart``, written by ``user`` through the services."""
    from applications.med_foods.service_api import CustomFoodInput, FoodService
    from applications.med_nutrition.service_api import (
        AssessmentService,
        NutritionService,
        PeriodizationService,
        PhotoService,
        PlanService,
        PregnancyInput,
        PregnancyService,
        ProfileInput,
        SurveyService,
    )

    with clinic.as_user(user, side.organization) as actor:
        food = FoodService().create_custom_food(
            actor=actor,
            data=CustomFoodInput(name=f"Arroz {uuid4().hex[:6]}", nutrients=(("energy_kcal", Decimal("128")),)),
        )
        NutritionService().update_profile(
            actor=actor, chart_id=chart.sysid, data=ProfileInput(dietary_pattern="omnivore")
        )
        assessment = AssessmentService().start(actor=actor, chart_id=chart.sysid, idempotency_key=uuid4().hex)
        survey = SurveyService().start(
            actor=actor, chart_id=chart.sysid, kind="recall_24h", idempotency_key=uuid4().hex
        )
        plan = PlanService().draft(actor=actor, chart_id=chart.sysid, idempotency_key=uuid4().hex)
        pregnancy = PregnancyService().start(
            actor=actor,
            chart_id=chart.sysid,
            data=PregnancyInput(Decimal("60"), Decimal("165"), lmp_date=timezone.localdate() - timedelta(weeks=8)),
            idempotency_key=uuid4().hex,
        )
        import io

        from applications.med_nutrition.tests.helpers import png_bytes

        photo = PhotoService().add_photo(
            actor=actor,
            chart_id=chart.sysid,
            pose="front",
            taken_on=timezone.localdate(),
            stream=io.BytesIO(png_bytes()),
            idempotency_key=uuid4().hex,
        )
        periodization = PeriodizationService().create(
            actor=actor, chart_id=chart.sysid, title="Ciclo", idempotency_key=uuid4().hex
        )
    del food, pregnancy
    return {
        "profile": ("NutritionService", "profile", {"chart_id": chart.sysid}),
        "assessment": ("AssessmentService", "assessment", {"assessment_id": assessment.header.sysid}),
        "survey": ("SurveyService", "survey", {"survey_id": survey.header.sysid}),
        "plan": ("PlanService", "plan", {"plan_id": plan.header.sysid}),
        "pregnancy": ("PregnancyService", "active", {"chart_id": chart.sysid}),
        "photo": ("PhotoService", "photo_url", {"photo_id": photo.sysid}),
        "periodization": ("PeriodizationService", "periodization", {"periodization_id": periodization.sysid}),
    }


def _read(clinic, user, organization, target):
    from applications.med_nutrition import service_api

    service, method, kwargs = target
    with clinic.as_user(user, organization) as actor:
        return getattr(getattr(service_api, service)(), method)(actor=actor, **kwargs)


@pytest.fixture
def matrix(clinic):
    from applications.med_foods.service_api import FoodService
    from applications.med_nutrition.tests.helpers import patient_with_chart, setup_workspace

    for side in (clinic.a, clinic.b):
        setup_workspace(clinic, side)
        with clinic.as_user(side.admin, side.organization) as admin:
            FoodService().setup(actor=admin, member_group_ids=(side.groups["professionals"],), idempotency_key="lib")
    _patient, shared_chart = patient_with_chart(clinic, birth_date=date(1991, 2, 2), sex="female")
    _solo_patient, solo_chart = patient_with_chart(clinic, archive="solo", birth_date=date(1985, 5, 5), sex="female")
    return {
        "shared": _records(clinic, clinic.a, clinic.a.nutritionist, shared_chart),
        "personal": _records(clinic, clinic.a, clinic.a.solo, solo_chart),
    }


READERS = {
    # The shared archive is of the professionals' group; the personal one only of its owner. The organization's
    # administrator reads no chart without a grant of the record (a rule of the Core since v0.6, medvita-core#218),
    # and never organization B.
    "shared": {"nutritionist", "nutrologist", "doctor", "solo"},
    "personal": {"solo"},
}
DENIED = ("reception", "finance", "nutritionist", "doctor", "nutrologist", "solo", "admin")


def test_who_reads_each_clinical_record(clinic, matrix, subtests):
    from applications.med_nutrition import service_api

    for archive, targets in matrix.items():
        for kind, target in targets.items():
            for role in DENIED:
                user = getattr(clinic.a, role)
                with subtests.test(archive=archive, kind=kind, role=role):
                    if role in READERS[archive]:
                        assert _read(clinic, user, clinic.org_a, target) is not None
                    else:
                        with pytest.raises(NotFound) as refused:
                            _read(clinic, user, clinic.org_a, target)
                        # The same refusal as for a record that does not exist.
                        service, method, kwargs = target
                        missing = {name: uuid4() for name in kwargs}
                        with clinic.as_user(clinic.a.nutritionist) as actor, pytest.raises(NotFound) as unknown:
                            getattr(getattr(service_api, service)(), method)(actor=actor, **missing)
                        assert str(refused.value) == str(unknown.value)
            with subtests.test(archive=archive, kind=kind, role="organization B"):
                with pytest.raises(NotFound):
                    _read(clinic, clinic.b.nutritionist, clinic.org_b, target)
                with pytest.raises(NotFound):
                    _read(clinic, clinic.b.admin, clinic.org_b, target)
