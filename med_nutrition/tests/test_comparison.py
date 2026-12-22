"""Evolution and comparison (#104): the previous assessment, what the draft gives before it is saved, the WHO
points, the weighings of a pregnancy, the details of a survey and the clinic's day behind every date."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from unittest import mock

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound

from .. import comparison
from ..service_api import (
    AssessmentService,
    NutritionService,
    PhotoService,
    PregnancyInput,
    PregnancyService,
    ProfileInput,
    SurveyItemInput,
    SurveyService,
)
from .helpers import clinic_day, patient_with_chart, setup_workspace

FOLDS = (("skinfold_chest_mm", 12), ("skinfold_abdominal_mm", 22), ("skinfold_thigh_mm", 16))
JP3 = "bodycomp.jp3_male"


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


@pytest.fixture
def chart_of(clinic):
    setup_workspace(clinic)
    setup_workspace(clinic, clinic.b)

    def made(**values):
        values.setdefault("birth_date", date(1990, 6, 1))
        values.setdefault("sex", "male")
        return patient_with_chart(clinic, **values)

    return made


def assess(actor, chart, days_ago, measures, *, protocols=(), finalize=True, key=None):
    """An assessment made ``days_ago`` days ago with its measures, finalized unless told otherwise."""
    service = AssessmentService()
    moment = timezone.now() - timedelta(days=days_ago)
    with mock.patch("django.utils.timezone.now", return_value=moment):
        info = service.start(actor=actor, chart_id=chart.sysid, idempotency_key=key or f"a-{chart.sysid}-{days_ago}")
        info = service.set_measures(
            actor=actor,
            assessment_id=info.header.sysid,
            measures=tuple((code, Decimal(str(value))) for code, value in measures),
            expected_revision=info.header.revision,
        )
        if protocols:
            info = service.compute(
                actor=actor,
                assessment_id=info.header.sysid,
                protocols=protocols,
                expected_revision=info.header.revision,
            )
        if finalize:
            info = service.finalize(
                actor=actor, assessment_id=info.header.sysid, expected_revision=info.header.revision
            ).assessment
    return info


def denied(clinic, call):
    """Who does not read the chart and who belongs to the other clinic get the same answer: it does not exist."""
    for user, side in ((clinic.a.reception, clinic.a), (clinic.a.finance, clinic.a), (clinic.b.nutritionist, clinic.b)):
        with clinic.as_user(user, side.organization) as actor, pytest.raises(NotFound):
            call(actor)


def test_the_previous_assessment_with_the_last_value_of_each_measure(clinic, chart_of):
    _patient, chart = chart_of()
    service = AssessmentService()
    with clinic.as_user(clinic.a.nutritionist) as actor:
        assess(actor, chart, 90, (("weight_kg", 76), ("height_cm", 175), ("hip_cm", 98)))
        second = assess(actor, chart, 40, (("weight_kg", 73), ("height_cm", 175), ("waist_cm", 87)))
        draft = assess(actor, chart, 0, (("weight_kg", 71),), finalize=False)
        found = service.previous(actor=actor, assessment_id=draft.header.sysid)
        values = {item.code: item for item in found.measures}
        assert found.header.sysid == second.header.sysid and found.header.waist_cm == Decimal("87.00")
        assert values["weight_kg"].value == 73
        # Not measured last time: the older value, with its own date.
        assert values["hip_cm"].value == 98 and values["hip_cm"].assessed_at < found.header.assessed_at
        # A correction takes the place of what it corrects: the comparison goes one further back.
        fixed = service.supersede(actor=actor, assessment_id=second.header.sysid, idempotency_key="fix")
        assert service.previous(actor=actor, assessment_id=fixed.header.sysid).header.weight_kg == 76
    denied(clinic, lambda actor: service.previous(actor=actor, assessment_id=draft.header.sysid))


def test_what_the_draft_gives_is_what_saving_stores(clinic, chart_of):
    _patient, chart = chart_of()
    service = AssessmentService()
    measures = (("weight_kg", Decimal(71)), ("height_cm", Decimal(175)), *((k, Decimal(v)) for k, v in FOLDS))
    with clinic.as_user(clinic.a.nutritionist) as actor:
        draft = service.start(actor=actor, chart_id=chart.sysid, idempotency_key="draft")
        missing = service.preview(actor=actor, assessment_id=draft.header.sysid, measures=measures[:2])
        option = next(item for item in missing.protocols if item.code == JP3)
        assert not option.available and option.missing_skinfolds == 3
        shown = service.preview(actor=actor, assessment_id=draft.header.sysid, measures=measures, protocols=(JP3,))
        # Nothing was written: the draft has the same revision and no measure.
        same = service.assessment(actor=actor, assessment_id=draft.header.sysid)
        assert same.measures == () and same.header.revision == draft.header.revision
        saved = service.set_measures(
            actor=actor, assessment_id=draft.header.sysid, measures=measures, expected_revision=draft.header.revision
        )
        saved = service.compute(
            actor=actor,
            assessment_id=draft.header.sysid,
            protocols=(JP3,),
            expected_revision=saved.header.revision,
        )
    assert (shown.bmi, shown.bmi_class) == (saved.header.bmi, saved.header.bmi_class)
    assert [item.fat_percent for item in shown.compositions] == [item.fat_percent for item in saved.compositions]
    assert [item.lean_mass_kg for item in shown.compositions] == [item.lean_mass_kg for item in saved.compositions]
    denied(clinic, lambda actor: service.preview(actor=actor, assessment_id=draft.header.sysid, measures=measures))
    with clinic.as_user(clinic.a.nutrologist) as other, pytest.raises(Forbidden):
        service.preview(actor=other, assessment_id=draft.header.sysid, measures=measures)
    with clinic.as_user(clinic.a.nutritionist) as actor:
        service.finalize(actor=actor, assessment_id=draft.header.sysid, expected_revision=saved.header.revision)
        with pytest.raises(Conflict):
            service.preview(actor=actor, assessment_id=draft.header.sysid, measures=measures)


def test_the_expenditure_shown_is_the_one_saved_and_ages_with_the_measures(clinic, chart_of):
    _patient, chart = chart_of()
    service = AssessmentService()
    values = {
        "bmr_formula": "bmr.mifflin_st_jeor",
        "activity_factor": Decimal("1.375"),
        "activities": (("walking_moderate", 40, 3),),
        "clinical_adjustments": (("manual", -100, "Ajuste"),),
        "target_kcal": 1800,
    }
    with clinic.as_user(clinic.a.nutritionist) as actor:
        draft = assess(actor, chart, 0, (("weight_kg", 71), ("height_cm", 175)), finalize=False)
        shown = service.energy_preview(actor=actor, assessment_id=draft.header.sysid, **values)
        assert service.assessment(actor=actor, assessment_id=draft.header.sysid).energy is None
        options = {item.code: item for item in service.energy_formulas(actor=actor, assessment_id=draft.header.sysid)}
        assert options["bmr.mifflin_st_jeor"].kcal == shown.bmr_kcal
        saved = service.set_energy(
            actor=actor, assessment_id=draft.header.sysid, expected_revision=draft.header.revision, **values
        )
        assert (shown.bmr_kcal, shown.activities_kcal, shown.adjustments_kcal, shown.tee_kcal) == (
            saved.energy.bmr_kcal,
            saved.energy.activities_kcal,
            saved.energy.adjustments_kcal,
            saved.energy.tee_kcal,
        )
        assert not saved.energy.outdated
        with pytest.raises(InvalidInput):
            service.energy_preview(
                actor=actor, assessment_id=draft.header.sysid, **{**values, "activity_factor": Decimal(9)}
            )
        with mock.patch("django.utils.timezone.now", return_value=timezone.now() + timedelta(minutes=5)):
            changed = service.set_measures(
                actor=actor,
                assessment_id=draft.header.sysid,
                measures=(("weight_kg", Decimal(80)), ("height_cm", Decimal(175))),
                expected_revision=saved.header.revision,
            )
        assert changed.energy.outdated
    denied(clinic, lambda actor: service.energy_preview(actor=actor, assessment_id=draft.header.sysid, **values))


def test_growth_points_of_the_chart_in_one_read(clinic, chart_of, django_assert_max_num_queries):
    birth = clinic_day() - timedelta(days=365 * 10)
    _patient, chart = chart_of(birth_date=birth)
    service = AssessmentService()
    with clinic.as_user(clinic.a.nutritionist) as actor:
        for number in range(3):
            last = assess(actor, chart, 200 - number * 60, (("weight_kg", 32 + number), ("height_cm", 138 + number)))
        found = service.growth(actor=actor, assessment_id=last.header.sysid, indicator="bmi_for_age")
        assert [point.age_months for point in found] == sorted(point.age_months for point in found)
        assert len(found) == 3 and found[-1].assessment_id == last.header.sysid
        assert found[-1].zscore == next(g.zscore for g in last.growth if g.indicator == "bmi_for_age")
        assert service.growth(actor=actor, assessment_id=last.header.sysid, indicator="unknown") == ()
    denied(clinic, lambda actor: service.growth(actor=actor, assessment_id=last.header.sysid, indicator="bmi_for_age"))
    page = client_for(clinic.a.nutritionist).get(
        reverse("med_nutrition:growth_chart", args=(clinic.a.pk, last.header.sysid, "bmi_for_age"))
    )
    assert "anos" in page.content.decode() and "percentil" in page.content.decode()


def test_weighings_of_a_pregnancy_against_the_range(clinic, chart_of):
    _patient, chart = chart_of(sex="female")
    service = PregnancyService()
    with clinic.as_user(clinic.a.nutritionist) as actor:
        assess(actor, chart, 300, (("weight_kg", 60), ("height_cm", 165)))  # before the pregnancy: not a weighing
        assess(actor, chart, 42, (("weight_kg", 58), ("height_cm", 165)))
        assess(actor, chart, 1, (("weight_kg", 66.5), ("height_cm", 165)), finalize=False)
        started = service.start(
            actor=actor,
            chart_id=chart.sysid,
            data=PregnancyInput(Decimal(61), Decimal(165), lmp_date=clinic_day() - timedelta(weeks=24)),
            idempotency_key="p1",
        )
        first, last = service.weighings(actor=actor, pregnancy_id=started.sysid)
    assert (first.gain_kg, first.situation) == (Decimal("-3.00"), "below")
    assert last.status == "draft" and last.gain_kg == Decimal("5.50") and last.situation == "within"
    assert last.expected_low_kg < last.gain_kg < last.expected_high_kg
    denied(clinic, lambda actor: service.weighings(actor=actor, pregnancy_id=started.sysid))


def test_the_details_of_a_draft_survey_change(clinic, chart_of):
    from applications.med_foods.service_api import CustomFoodInput, FoodService

    _patient, chart = chart_of(sex="female")
    with clinic.as_user(clinic.a.admin) as admin:
        FoodService().setup(actor=admin, member_group_ids=(clinic.a.groups["professionals"],), idempotency_key="lib")
    service = SurveyService()
    yesterday = clinic_day() - timedelta(days=1)
    with clinic.as_user(clinic.a.nutritionist) as actor:
        draft = service.start(actor=actor, chart_id=chart.sysid, kind="recall_24h", idempotency_key="s1")

        def change(who, revision, **values):
            data = {"kind": "recall_24h", "reference_date": yesterday, "lactating": False, **values}
            return service.update_details(actor=who, survey_id=draft.header.sysid, expected_revision=revision, **data)

        changed = change(actor, draft.header.revision, kind="habitual_day", lactating=True)
        assert (changed.header.kind, changed.header.reference_date) == ("habitual_day", yesterday)
        assert changed.life_stage == "lactation"
        with pytest.raises(Conflict):
            change(actor, draft.header.revision)
        with pytest.raises(InvalidInput):
            change(actor, changed.header.revision, kind="weekly")
        food = FoodService().create_custom_food(
            actor=actor, data=CustomFoodInput(name="Arroz", nutrients=(("energy_kcal", Decimal(128)),))
        )
        filled = service.add_item(
            actor=actor,
            survey_id=draft.header.sysid,
            data=SurveyItemInput(food.ref, Decimal(100), meal="Almoço"),
            expected_revision=changed.header.revision,
        )
        with pytest.raises(InvalidInput) as refused:
            change(actor, filled.header.revision, kind="ffq")
        assert "kind" in refused.value.errors
    denied(clinic, lambda who: change(who, filled.header.revision))
    with clinic.as_user(clinic.a.nutrologist) as other, pytest.raises(Forbidden):
        change(other, filled.header.revision)


def test_the_wanted_weight_of_the_profile(clinic, chart_of):
    _patient, chart = chart_of()
    service = NutritionService()
    with clinic.as_user(clinic.a.nutritionist) as actor:
        saved = service.update_profile(
            actor=actor, chart_id=chart.sysid, data=ProfileInput("omnivore", target_weight_kg=Decimal("70"))
        )
        assert saved.target_weight_kg == Decimal("70.0")
        with pytest.raises(InvalidInput) as refused:
            service.update_profile(
                actor=actor,
                chart_id=chart.sysid,
                data=ProfileInput("omnivore", target_weight_kg=Decimal(900)),
                expected_revision=saved.revision,
            )
        assert "target_weight_kg" in refused.value.errors


def test_dates_follow_the_clock_of_the_clinic(clinic, chart_of, subtests):
    """22:30 of 9 March in São Paulo is already 10 March in UTC, the instance's day: the clinic's day counts."""
    import io

    from .helpers import png_bytes

    _patient, chart = chart_of(sex="female")
    clinic_date, instance_date = date(2026, 3, 9), date(2026, 3, 10)
    moment = datetime(2026, 3, 10, 1, 30, tzinfo=UTC)
    with mock.patch("django.utils.timezone.now", return_value=moment):
        assert timezone.localdate() == instance_date
        with clinic.as_user(clinic.a.nutritionist) as actor:
            with subtests.test("survey"):
                draft = SurveyService().start(
                    actor=actor,
                    chart_id=chart.sysid,
                    kind="recall_24h",
                    reference_date=clinic_date,
                    idempotency_key="day",
                )
                with pytest.raises(InvalidInput):
                    SurveyService().update_details(
                        actor=actor,
                        survey_id=draft.header.sysid,
                        kind="recall_24h",
                        reference_date=instance_date,
                        expected_revision=draft.header.revision,
                    )
            with subtests.test("photo"), pytest.raises(InvalidInput):
                PhotoService().add_photo(
                    actor=actor,
                    chart_id=chart.sysid,
                    pose="front",
                    taken_on=instance_date,
                    stream=io.BytesIO(png_bytes()),
                    idempotency_key="photo",
                )
            with subtests.test("pregnancy"):
                started = PregnancyService().start(
                    actor=actor,
                    chart_id=chart.sysid,
                    data=PregnancyInput(Decimal(60), Decimal(165), lmp_date=clinic_date - timedelta(weeks=20)),
                    idempotency_key="p",
                )
                assert started.gestational_days == 140
                with pytest.raises(InvalidInput):
                    PregnancyService().end(
                        actor=actor,
                        pregnancy_id=started.sysid,
                        ended_on=instance_date,
                        expected_revision=started.revision,
                    )
                ended = PregnancyService().end(
                    actor=actor, pregnancy_id=started.sysid, ended_on=clinic_date, expected_revision=started.revision
                )
                assert ended.ended_on == clinic_date


def test_the_words_of_a_change():
    assert (
        comparison.quantity(Decimal("21.40"), "%") == "21,4%" and comparison.quantity(Decimal("71.00"), "kg") == "71 kg"
    )
    assert comparison.signed(Decimal("-2.00"), "kg") == "−2 kg" and comparison.signed(Decimal(0), "kg") == "Igual"
    assert comparison.signed(None, "kg") == "—" and comparison.change(Decimal("1.5"), "cm") == "1,5 cm a mais"
    assert comparison.age(3800, 124) == "10 anos e 4 meses" and comparison.age(20, 0) == "20 dias"

    class Row:
        def __init__(self, fat, protocol):
            self.fat_percent, self.fat_protocol = Decimal(fat), protocol

    # Two methods do not measure the same thing: no difference between them.
    assert comparison.fat_difference(Row(21, "jp3"), Row(23, "jp3")) == -2
    assert comparison.fat_difference(Row(21, "jp3"), Row(23, "bia")) is None
