"""The nutrition anamnesis and the assessment summary as sections of the chart's encounters (RF-03)."""

from __future__ import annotations

from uuid import uuid4

import pytest

from skeleton.service_api import InvalidInput

from ..sections import ANAMNESIS, SUMMARY
from ..service_api import NutritionService
from .helpers import patient_with_chart, setup_workspace

ANAMNESIS_DATA = (
    ("bowel_habit", "regular"),
    ("water_intake_ml", 2000),
    ("appetite", "normal"),
    ("chewing", "fast"),
    ("diet_history", "Low carb em 2024."),
    ("sleep_hours", "7.5"),
    ("alcohol", "occasional"),
    ("smoking", "never"),
)


def records():
    from applications.med_records.service_api import RecordsService

    return RecordsService()


def test_the_sections_validate_seal_and_verify_through_the_records_service(clinic):
    _patient, chart = patient_with_chart(clinic)
    with clinic.as_user(clinic.a.nutritionist) as actor:
        encounter = records().start_encounter(actor=actor, chart_id=chart.sysid, idempotency_key=uuid4().hex)
        with pytest.raises(InvalidInput):
            records().save_section(
                actor=actor,
                encounter_id=encounter.header.sysid,
                section_type=ANAMNESIS,
                data=(("water_intake_ml", 20000),),
                expected_revision=encounter.header.revision,
            )
        encounter_id = encounter.header.sysid
        revision = encounter.header.revision
        saved = records().save_section(
            actor=actor,
            encounter_id=encounter_id,
            section_type=ANAMNESIS,
            data=ANAMNESIS_DATA,
            expected_revision=revision,
        )
        revision = saved.header.revision
        saved = records().save_section(
            actor=actor,
            encounter_id=encounter_id,
            section_type=SUMMARY,
            data=(("weight_kg", "72.4"), ("height_cm", "168"), ("bmi", "25.7"), ("bmi_class", "Sobrepeso")),
            expected_revision=revision,
        )
        revision = saved.header.revision
        records().sign_encounter(actor=actor, encounter_id=encounter_id, expected_revision=revision)
        assert records().verify_encounter(actor=actor, encounter_id=encounter_id).valid


@pytest.mark.parametrize(
    ("field", "value"),
    [("water_intake_ml", -1), ("sleep_hours", "25"), ("appetite", "huge"), ("alcohol", "sometimes")],
)
def test_values_out_of_range_are_refused_by_the_records_app(clinic, field, value):
    _patient, chart = patient_with_chart(clinic)
    with clinic.as_user(clinic.a.nutritionist) as actor:
        encounter = records().start_encounter(actor=actor, chart_id=chart.sysid, idempotency_key=uuid4().hex)
        encounter_id = encounter.header.sysid
        revision = encounter.header.revision
        with pytest.raises(InvalidInput):
            records().save_section(
                actor=actor,
                encounter_id=encounter_id,
                section_type=ANAMNESIS,
                data=((field, value),),
                expected_revision=revision,
            )


def test_the_specialty_templates_are_created_in_the_archive(clinic):
    setup_workspace(clinic)
    with clinic.as_user(clinic.a.nutritionist) as actor:
        first = NutritionService().create_templates(actor=actor, idempotency_key="templates")
        assert NutritionService().create_templates(actor=actor, idempotency_key="templates") == first
        names = {item.name for item in records().templates(actor=actor, archive_id=clinic.a.shared_archive)}
    assert {"Consulta de nutrologia", "Consulta de nutrição"} <= names
    with clinic.as_user(clinic.a.reception) as actor, pytest.raises(Exception) as refused:
        NutritionService().create_templates(actor=actor, idempotency_key="templates")
    assert type(refused.value).__name__ == "NotFound"
