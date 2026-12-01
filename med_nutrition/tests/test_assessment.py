"""Nutrition assessments: measures, results with the formula version, the seal, the summary in the chart."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest

from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound
from skeleton.testing.service_api import assert_service_contract

from ..service_api import AssessmentService
from .helpers import patient_with_chart, setup_workspace

ADULT = (
    ("weight_kg", Decimal("80")),
    ("height_cm", Decimal("175")),
    ("skinfold_chest_mm", Decimal("12")),
    ("skinfold_abdominal_mm", Decimal("25")),
    ("skinfold_thigh_mm", Decimal("18")),
)


def service():
    return AssessmentService()


@pytest.fixture
def adult(clinic):
    setup_workspace(clinic)
    patient, chart = patient_with_chart(clinic, birth_date=date(1990, 3, 10), sex="male")
    return clinic, patient, chart


def test_service_contract():
    assert_service_contract(AssessmentService)


def test_measures_bmi_composition_and_finalize(adult):
    clinic, patient, chart = adult
    with clinic.as_user(clinic.a.nutritionist) as actor:
        draft = service().start(actor=actor, chart_id=chart.sysid, idempotency_key="a1")
        assert draft.header.code.startswith("A") and draft.sex == "male" and draft.age_months >= 400
        assert (
            service().start(actor=actor, chart_id=chart.sysid, idempotency_key="a1").header.sysid == draft.header.sysid
        )
        info = service().set_measures(
            actor=actor, assessment_id=draft.header.sysid, measures=ADULT, expected_revision=draft.header.revision
        )
        assert info.header.bmi == Decimal("26.1") and info.header.bmi_class == "overweight"
        options = {item.code: item for item in service().protocols(actor=actor, assessment_id=draft.header.sysid)}
        assert options["bodycomp.jp3_male"].available and not options["bodycomp.jp3_male"].checked
        assert not options["bodycomp.jp7"].available
        with pytest.raises(InvalidInput) as refused:
            service().compute(
                actor=actor,
                assessment_id=draft.header.sysid,
                protocols=("bodycomp.jp7",),
                expected_revision=info.header.revision,
            )
        assert "protocols.bodycomp.jp7" in refused.value.errors
        info = service().compute(
            actor=actor,
            assessment_id=draft.header.sysid,
            protocols=("bodycomp.jp3_male",),
            expected_revision=info.header.revision,
        )
        (composition,) = info.compositions
        assert (composition.protocol_code, composition.protocol_version, composition.fat_formula) == (
            "bodycomp.jp3_male",
            1,
            "fat.siri",
        )
        assert composition.fat_mass_kg + composition.lean_mass_kg == Decimal("80.0")
        assert info.growth == ()  # adults have no WHO indicator
        result = service().finalize(
            actor=actor, assessment_id=draft.header.sysid, expected_revision=info.header.revision
        )
        assert result.assessment.sealed and result.assessment.header.status == "final" and result.assessment.seal_digest
        assert not result.summary_saved and result.summary_reason == ""
        with pytest.raises(Conflict) as final:
            service().set_measures(
                actor=actor,
                assessment_id=draft.header.sysid,
                measures=ADULT,
                expected_revision=result.assessment.header.revision,
            )
        assert final.value.code == "final"
        corrected = service().supersede(actor=actor, assessment_id=draft.header.sysid, idempotency_key="a2")
        assert corrected.supersedes_id == draft.header.sysid and dict(corrected.measures)["weight_kg"] == Decimal(
            "80.00"
        )
        listed = service().assessments(actor=actor, chart_id=chart.sysid)
        assert {item.sysid for item in listed} == {draft.header.sysid, corrected.header.sysid}


def test_a_finalized_assessment_does_not_change_by_sql(adult):
    from django.db import DatabaseError, connection, transaction

    clinic, _patient, chart = adult
    with clinic.as_user(clinic.a.nutritionist) as actor:
        draft = service().start(actor=actor, chart_id=chart.sysid, idempotency_key="a1")
        info = service().set_measures(
            actor=actor, assessment_id=draft.header.sysid, measures=ADULT[:2], expected_revision=1
        )
        service().finalize(actor=actor, assessment_id=draft.header.sysid, expected_revision=info.header.revision)
        for statement in (
            "UPDATE med_nutrition_assessment SET note = 'x' WHERE sysid = %s",
            "UPDATE med_nutrition_anthropometricmeasure SET value = 1 WHERE assessment_id = %s",
        ):
            with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
                cursor.execute(statement, [str(draft.header.sysid)])
        # The model refuses too, before the database.
        from ..models import AnthropometricMeasure, Assessment

        for row, field, value in (
            (Assessment.objects.get(pk=draft.header.sysid), "note", "x"),
            (AnthropometricMeasure.objects.filter(assessment_id=draft.header.sysid).first(), "value", Decimal("1")),
        ):
            setattr(row, field, value)
            with pytest.raises(Exception) as refused, transaction.atomic():
                row.save()
            assert type(refused.value).__name__ == "RecordSealed"


def test_finalize_needs_a_measure_and_only_the_author_writes(adult):
    clinic, _patient, chart = adult
    with clinic.as_user(clinic.a.nutritionist) as actor:
        draft = service().start(actor=actor, chart_id=chart.sysid, idempotency_key="a1")
        with pytest.raises(Conflict) as empty:
            service().finalize(actor=actor, assessment_id=draft.header.sysid, expected_revision=draft.header.revision)
        assert empty.value.code == "empty"
        with pytest.raises(InvalidInput) as invalid:
            service().set_measures(
                actor=actor, assessment_id=draft.header.sysid, measures=(("weight_kg", "0.1"),), expected_revision=1
            )
        assert "measures.weight_kg" in invalid.value.errors
    with clinic.as_user(clinic.a.nutrologist) as other:
        assert service().assessment(actor=other, assessment_id=draft.header.sysid).header.code == draft.header.code
        with pytest.raises(Forbidden):
            service().set_measures(actor=other, assessment_id=draft.header.sysid, measures=ADULT, expected_revision=1)
    for user in (clinic.a.reception, clinic.a.finance):
        with clinic.as_user(user) as actor, pytest.raises(NotFound):
            service().assessment(actor=actor, assessment_id=draft.header.sysid)


def test_a_child_gets_who_indicators(clinic):
    setup_workspace(clinic)
    today = date.today()
    birth = date(today.year - 3, today.month, min(today.day, 28))
    _patient, chart = patient_with_chart(clinic, birth_date=birth, sex="female")
    with clinic.as_user(clinic.a.nutritionist) as actor:
        draft = service().start(actor=actor, chart_id=chart.sysid, idempotency_key="c1")
        info = service().set_measures(
            actor=actor,
            assessment_id=draft.header.sysid,
            measures=(("weight_kg", Decimal("14")), ("height_cm", Decimal("95")), ("head_cm", Decimal("49"))),
            expected_revision=1,
        )
    indicators = {item.indicator: item for item in info.growth}
    assert set(indicators) == {
        "weight_for_age",
        "bmi_for_age",
        "height_for_age",
        "head_circumference_for_age",
        "weight_for_height",
    }
    assert indicators["bmi_for_age"].reference == "who2006" and info.header.bmi_class in ("normal", "overweight_risk")
    assert info.bmi_zscore == indicators["bmi_for_age"].zscore


def test_the_summary_goes_to_the_draft_encounter_and_is_sealed_with_it(adult):
    from applications.med_records.service_api import RecordsService

    clinic, _patient, chart = adult
    with clinic.as_user(clinic.a.nutritionist) as actor:
        encounter = RecordsService().start_encounter(actor=actor, chart_id=chart.sysid, idempotency_key=uuid4().hex)
        draft = service().start(
            actor=actor, chart_id=chart.sysid, encounter_id=encounter.header.sysid, idempotency_key="a1"
        )
        info = service().set_measures(
            actor=actor, assessment_id=draft.header.sysid, measures=ADULT[:2], expected_revision=1
        )
        result = service().finalize(
            actor=actor, assessment_id=draft.header.sysid, expected_revision=info.header.revision
        )
        assert result.summary_saved
        current = RecordsService().encounter(actor=actor, encounter_id=encounter.header.sysid)
        (section,) = [item for item in current.sections if item.section_type == "med_nutrition.assessment_summary"]
        signed = RecordsService().sign_encounter(
            actor=actor, encounter_id=encounter.header.sysid, expected_revision=current.header.revision
        )
        assert RecordsService().verify_encounter(actor=actor, encounter_id=signed.header.sysid).valid
        assert section


def test_another_archive_and_organization_b_do_not_read(clinic):
    setup_workspace(clinic)
    setup_workspace(clinic, clinic.b)
    _patient, solo_chart = patient_with_chart(clinic, archive="solo", birth_date=date(1985, 1, 1), sex="female")
    with clinic.as_user(clinic.a.solo) as actor:
        draft = service().start(actor=actor, chart_id=solo_chart.sysid, idempotency_key="s1")
    with clinic.as_user(clinic.a.nutritionist) as actor, pytest.raises(NotFound):
        service().assessment(actor=actor, assessment_id=draft.header.sysid)
    with clinic.as_user(clinic.b.nutritionist, clinic.org_b) as actor, pytest.raises(NotFound):
        service().assessment(actor=actor, assessment_id=draft.header.sysid)
