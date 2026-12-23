"""Energy expenditure of an assessment and the pregnancy follow-up, through the services and the pages."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.test import Client
from django.urls import reverse

from skeleton.service_api import Conflict, InvalidInput, NotFound
from skeleton.testing.service_api import assert_service_contract

from ..service_api import AssessmentService, PregnancyInput, PregnancyService
from .helpers import clinic_day, patient_with_chart, setup_workspace

ADULT = (("weight_kg", Decimal("70")), ("height_cm", Decimal("170")))


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def test_service_contract():
    assert_service_contract(PregnancyService)


@pytest.fixture
def draft(clinic):
    setup_workspace(clinic)
    patient, chart = patient_with_chart(clinic, birth_date=date(1990, 6, 1), sex="female")
    with clinic.as_user(clinic.a.nutritionist) as actor:
        info = AssessmentService().start(actor=actor, chart_id=chart.sysid, idempotency_key="a1")
        info = AssessmentService().set_measures(
            actor=actor, assessment_id=info.header.sysid, measures=ADULT, expected_revision=info.header.revision
        )
    return clinic, chart, info


def test_rn02_rn03_energy_with_the_formula_and_the_four_parts(draft):
    clinic, _chart, info = draft
    service = AssessmentService()
    with clinic.as_user(clinic.a.nutritionist) as actor:
        options = {item.code: item for item in service.energy_formulas(actor=actor, assessment_id=info.header.sysid)}
        assert options["bmr.mifflin_st_jeor"].available and not options["bmr.cunningham"].available
        with pytest.raises(InvalidInput) as refused:
            service.set_energy(
                actor=actor,
                assessment_id=info.header.sysid,
                bmr_formula="bmr.cunningham",
                activity_factor=Decimal("1.2"),
                expected_revision=info.header.revision,
            )
        assert "bmr_formula" in refused.value.errors
        result = service.set_energy(
            actor=actor,
            assessment_id=info.header.sysid,
            bmr_formula="bmr.mifflin_st_jeor",
            activity_factor=Decimal("1.55"),
            activities=(("walking_moderate", 60, 7),),
            clinical_adjustments=(("deficit", -500, "Déficit para perda de peso"),),
            target_kcal=1800,
            target_macros=(("protein_g", 100), ("carbohydrate_g", 200), ("lipid_g", 60)),
            expected_revision=info.header.revision,
        )
    energy = result.energy
    years = Decimal(result.age_months) / 12
    bmr = Decimal(700) + Decimal("1062.5") - 5 * years - 161
    assert energy.bmr_formula == "bmr.mifflin_st_jeor" and energy.bmr_formula_version == 1 and not energy.checked
    assert energy.bmr_kcal == int(bmr.quantize(Decimal(1)))
    assert energy.activities_kcal == 245  # 3.5 MET × 70 kg × 1 h × 7 ÷ 7
    assert energy.adjustments_kcal == -500
    assert energy.tee_kcal == int((bmr * Decimal("1.55") + 245 - 500).quantize(Decimal(1)))
    assert dict(energy.target_macros) == {"carbohydrate_g": 200, "lipid_g": 60, "protein_g": 100}


def test_pregnancy_follow_up_and_the_energy_addition(draft):
    clinic, chart, _info = draft
    lmp = clinic_day() - timedelta(weeks=20)
    service = PregnancyService()
    with clinic.as_user(clinic.a.nutritionist) as actor:
        started = service.start(
            actor=actor,
            chart_id=chart.sysid,
            data=PregnancyInput(Decimal("60"), Decimal("165"), lmp_date=lmp),
            idempotency_key="g1",
        )
        assert started.pre_pregnancy_bmi == Decimal("22.0") and started.trimester == "t2"
        assert (started.gain_class, started.gain_low_kg, started.gain_high_kg) == (
            "normal",
            Decimal("11.5"),
            Decimal("16"),
        )
        with pytest.raises(Conflict):
            service.start(
                actor=actor,
                chart_id=chart.sysid,
                data=PregnancyInput(Decimal("60"), Decimal("165"), lmp_date=lmp),
                idempotency_key="g2",
            )
        with pytest.raises(InvalidInput):
            service.start(
                actor=actor,
                chart_id=chart.sysid,
                data=PregnancyInput(Decimal("60"), Decimal("165")),
                idempotency_key="g3",
            )
        assessment = AssessmentService().start(actor=actor, chart_id=chart.sysid, idempotency_key="a2")
        assert assessment.pregnancy_id == started.sysid
        assessment = AssessmentService().set_measures(
            actor=actor,
            assessment_id=assessment.header.sysid,
            measures=ADULT,
            expected_revision=assessment.header.revision,
        )
        result = AssessmentService().set_energy(
            actor=actor,
            assessment_id=assessment.header.sysid,
            bmr_formula="bmr.harris_benedict_1984",
            activity_factor=Decimal("1.2"),
            expected_revision=assessment.header.revision,
        )
        assert result.energy.clinical_adjustments == (("pregnancy_t2", 340, "Gestação, 2º trimestre (IOM)"),)
        ended = service.end(
            actor=actor, pregnancy_id=started.sysid, ended_on=clinic_day(), expected_revision=started.revision
        )
        assert ended.status == "ended" and service.active(actor=actor, chart_id=chart.sysid) is None
    with clinic.as_user(clinic.a.reception) as actor, pytest.raises(NotFound):
        service.active(actor=actor, chart_id=chart.sysid)


def test_the_core_lab_results_photograph_the_trimester(draft):
    from applications.med_patients.service_api import clinic_today
    from applications.med_records.service_api import RecordsService

    from ..service_api import pregnancy_status

    clinic, chart, _info = draft
    lmp = clinic_day() - timedelta(weeks=30)
    with clinic.as_user(clinic.a.nutritionist) as actor:
        PregnancyService().start(
            actor=actor,
            chart_id=chart.sysid,
            data=PregnancyInput(Decimal("60"), Decimal("165"), lmp_date=lmp),
            idempotency_key="g1",
        )
        assert pregnancy_status(actor=actor, patient_id=chart.patient_id, on=clinic_day()) == "t3"
        # The chart counts by the clinic's day, which near midnight is not the day of the server.
        results = RecordsService().draft_lab_results(
            actor=actor, chart_id=chart.sysid, collected_on=clinic_today(actor=actor), idempotency_key="r1"
        )
    assert results.pregnancy == "t3"
    with clinic.as_user(clinic.a.reception) as actor:
        assert pregnancy_status(actor=actor, patient_id=chart.patient_id, on=clinic_day()) is None


def test_pages_of_energy_and_pregnancy(draft):
    clinic, chart, info = draft
    nutritionist = client_for(clinic.a.nutritionist)
    energy = reverse("med_nutrition:assessment_energy", args=(clinic.a.pk, info.header.sysid))
    page = nutritionist.get(energy)
    assert page.status_code == 200
    saved = nutritionist.post(
        energy,
        {
            "revision": info.header.revision,
            "bmr_formula": "bmr.mifflin_st_jeor",
            "activity_factor": "1.2",
            "activity_0": "yoga",
            "minutes_0": "60",
            "days_0": "2",
        },
    )
    assert saved.status_code == 302
    edit = nutritionist.get(reverse("med_nutrition:assessment_edit", args=(clinic.a.pk, info.header.sysid)))
    assert b"Gasto e meta" in edit.content
    # G1 (2026-12-15): until a professional of the organization validates the formula, it says so.
    assert "não validada pela clínica".encode() in page.content
    assert "Não validado pela clínica".encode() in edit.content
    from applications.med_scheduling.service_api import SchedulingService

    from ..service_api import NutritionService

    with clinic.as_user(clinic.a.admin) as admin:
        SchedulingService().register_professional(
            actor=admin,
            display_name="Dra. Valida",
            council="crn",
            council_number="1",
            council_region=3,
            membership_user_id=clinic.a.admin.pk,
            idempotency_key="validator",
        )
    with clinic.as_user(clinic.a.admin) as admin:
        item = next(
            row for row in NutritionService().validation_items(actor=admin) if row.code == "bmr.mifflin_st_jeor"
        )
        NutritionService().validate(
            actor=admin, kind=item.kind, code=item.code, version=item.version, fingerprint=item.fingerprint
        )
    edit = nutritionist.get(reverse("med_nutrition:assessment_edit", args=(clinic.a.pk, info.header.sysid)))
    assert "Validado pela clínica".encode() in edit.content and b"Dra. Valida" in edit.content
    pregnancy = reverse("med_nutrition:pregnancy", args=(clinic.a.pk, chart.sysid))
    assert nutritionist.get(pregnancy).status_code == 200
    lmp = (clinic_day() - timedelta(weeks=12)).isoformat()
    assert (
        nutritionist.post(pregnancy, {"lmp_date": lmp, "pre_pregnancy_weight_kg": "58", "height_cm": "160"}).status_code
        == 302
    )
    page = nutritionist.get(pregnancy).content.decode()
    # In the format the browser reads: a localized value shows an empty input, and saving would erase the date.
    assert "Encerrar acompanhamento" in page and f'name="lmp_date" value="{lmp}"' in page
    for user in (clinic.a.reception, clinic.a.finance):
        assert client_for(user).get(pregnancy).status_code == 404
        assert client_for(user).get(energy).status_code == 404
