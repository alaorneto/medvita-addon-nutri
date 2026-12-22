"""The screens about one patient (#104): the tab by situation, the profile, the assessment, the pregnancy and the
survey, each with the next step; who reads nothing gets 404."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse

from ..service_api import (
    AssessmentService,
    NutritionService,
    PeriodizationService,
    PhaseInput,
    PregnancyInput,
    PregnancyService,
    ProfileInput,
    SurveyService,
)
from .helpers import clinic_day
from .test_comparison import FOLDS, JP3, assess, chart_of, client_for  # noqa: F401 - chart_of is a fixture


@pytest.fixture
def page_of(clinic):
    client = client_for(clinic.a.nutritionist)

    def get(name, *args, status=200):
        response = client.get(reverse(f"med_nutrition:{name}", args=(clinic.a.pk, *args)))
        assert response.status_code == status
        return response

    get.client = client
    return get


def test_the_tab_says_where_the_person_is(clinic, chart_of, page_of, subtests):  # noqa: F811
    with subtests.test("first visit"):
        patient, chart = chart_of()
        page = page_of("patient_section", patient.sysid)
        panel = page.context["panel"]
        assert panel["eyebrow"] == "Primeira consulta" and panel["primary"]["label"] == "Nova avaliação"
        body = page.content.decode()
        # Only the profile to fill in, never four empty lists; the intolerance says what it does in the plan.
        assert "<table" not in body and "Salvar perfil" in body and "O plano avisa quando reconhece" in body
        assert client_for(clinic.a.reception).get(page.wsgi_request.path).status_code == 404
    with subtests.test("measured, with the change and the wanted weight"):
        with clinic.as_user(clinic.a.nutritionist) as actor:
            NutritionService().update_profile(
                actor=actor, chart_id=chart.sysid, data=ProfileInput("omnivore", target_weight_kg=Decimal(70))
            )
            assess(actor, chart, 41, (("weight_kg", 73), ("height_cm", 175)))
            assess(actor, chart, 0, (("weight_kg", 71), ("height_cm", 175), ("waist_cm", 84)))
        panel = page_of("patient_section", patient.sysid).context["panel"]
        assert panel["title"].startswith("71 kg, 2 kg a menos que em ")
        assert "cintura 84 cm" in panel["detail"] and "peso desejado 70 kg, a 1 kg" in panel["detail"]
        assert panel["primary"]["label"] == "Novo plano" and "hoje" in panel["eyebrow"]
    with subtests.test("own draft first"):
        with clinic.as_user(clinic.a.nutritionist) as actor:
            AssessmentService().start(actor=actor, chart_id=chart.sysid, idempotency_key="open")
        assert page_of("patient_section", patient.sysid).context["panel"]["primary"]["label"] == "Continuar avaliação"
        other = client_for(clinic.a.nutrologist).get(
            reverse("med_nutrition:patient_section", args=(clinic.a.pk, patient.sysid))
        )
        assert other.context["panel"]["primary"]["label"] == "Novo plano"
    with subtests.test("training phase"):
        today = clinic_day()
        with clinic.as_user(clinic.a.nutritionist) as actor:
            cycle = PeriodizationService().create(
                actor=actor, chart_id=chart.sysid, title="Prova", idempotency_key="cycle"
            )
            for label, start, end, kcal in (("Base", 0, 9, 2100), ("Pico", 10, 20, None)):
                cycle = PeriodizationService().add_phase(
                    actor=actor,
                    periodization_id=cycle.sysid,
                    data=PhaseInput(
                        label,
                        "preparation",
                        today + timedelta(days=start),
                        today + timedelta(days=end),
                        target_kcal=kcal,
                    ),
                    expected_revision=cycle.revision,
                )
        panel = page_of("patient_section", patient.sysid).context["panel"]
        assert "fase Base" in panel["eyebrow"] and "2.100 kcal" in panel["detail"] and "Pico" in panel["detail"]
    with subtests.test("pregnancy"):
        patient, chart = chart_of(sex="female")
        with clinic.as_user(clinic.a.nutritionist) as actor:
            assess(actor, chart, 1, (("weight_kg", 66.5), ("height_cm", 165)), finalize=False)
            PregnancyService().start(
                actor=actor,
                chart_id=chart.sysid,
                data=PregnancyInput(Decimal(61), Decimal(165), lmp_date=clinic_day() - timedelta(weeks=24)),
                idempotency_key="p",
            )
        panel = page_of("patient_section", patient.sysid).context["panel"]
        assert panel["title"] == "24 semanas, ganho de peso dentro da faixa" and "rascunho" in panel["detail"]
        assert panel["primary"]["label"] == "Continuar avaliação" and panel["secondary"]["label"] == "Ver gestação"


def test_the_profile_page_and_its_allergies(clinic, chart_of, page_of):  # noqa: F811
    from applications.med_records.service_api import RecordsService

    patient, chart = chart_of()
    with clinic.as_user(clinic.a.nutritionist) as actor:
        RecordsService().add_allergy(
            actor=actor, chart_id=chart.sysid, substance="Amendoim", severity="severe", idempotency_key="al"
        )
    page = page_of("profile", patient.sysid, chart.sysid)
    body = page.content.decode()
    assert "Alergia grave: Amendoim" in body and "Registrar alergia" in body
    address = page.wsgi_request.path
    refused = page_of.client.post(address, {"dietary_pattern": "omnivore", "target_weight_kg": "900"})
    assert refused.status_code == 400 and "target_weight_kg" in refused.context["form"].errors
    saved = page_of.client.post(address, {"dietary_pattern": "omnivore", "target_weight_kg": "70,5"})
    assert saved.status_code == 302 and str(patient.sysid) in saved["Location"]
    # Without the revision of an existing profile the write is a stale one, never an overwrite.
    page_of.client.post(address, {"dietary_pattern": "vegan"})
    with clinic.as_user(clinic.a.nutritionist) as actor:
        profile = NutritionService().profile(actor=actor, chart_id=chart.sysid)
    assert profile.dietary_pattern == "omnivore" and profile.target_weight_kg == Decimal("70.5")
    for user, organization in ((clinic.a.reception, clinic.a.pk), (clinic.b.nutritionist, clinic.b.pk)):
        elsewhere = reverse("med_nutrition:profile", args=(organization, patient.sysid, chart.sysid))
        assert client_for(user).get(elsewhere).status_code == 404


def test_the_assessment_editor_compares_previews_and_goes_to_the_confirmation(clinic, chart_of, page_of):  # noqa: F811
    _patient, chart = chart_of()
    with clinic.as_user(clinic.a.nutritionist) as actor:
        assess(actor, chart, 40, (("weight_kg", 73), ("height_cm", 175), *FOLDS), protocols=(JP3,))
        draft = AssessmentService().start(actor=actor, chart_id=chart.sysid, idempotency_key="today")
    page = page_of("assessment_edit", draft.header.sysid)
    form = page.context["form"]
    assert (
        form.fields["weight_kg"].help_text == "Anterior: 73 kg" and form.fields["neck_cm"].help_text == "Nunca medido"
    )
    # An adult's height comes from the last assessment and says so.
    assert (
        form.initial["height_cm"] == Decimal("175.00") and form.fields["height_cm"].help_text == "Da última avaliação"
    )
    assert not any(row["checked"] for row in page.context["protocols"])
    address = page.wsgi_request.path
    typed = {"revision": draft.header.revision, "weight_kg": "71", "height_cm": "175"}
    typed.update({code: str(value) for code, value in FOLDS})
    shown = page_of.client.post(address, {**typed, "protocols": [JP3], "action": "preview"})
    body = shown.content.decode()
    assert shown.status_code == 200 and 'id="assessment-so-far"' in body and "<h1" not in body and "eram" in body
    with clinic.as_user(clinic.a.nutritionist) as actor:
        assert AssessmentService().assessment(actor=actor, assessment_id=draft.header.sysid).measures == ()
    # A value out of range in one field does not blank the others while one types.
    partial = page_of.client.post(address, {**typed, "waist_cm": "9999", "action": "preview"})
    assert partial.status_code == 200 and "IMC" in partial.content.decode()
    done = page_of.client.post(address, {**typed, "protocols": [JP3], "next": "finalize"})
    assert done["Location"].endswith("/finalize/")
    confirm = page_of.client.get(done["Location"])
    text = confirm.content.decode()
    assert "71 kg · 2 kg a menos" in text and "fica selada" in text
    assert "resumo vai para o atendimento" not in text  # not linked to an attendance
    with clinic.as_user(clinic.a.nutritionist) as actor:
        info = AssessmentService().assessment(actor=actor, assessment_id=draft.header.sysid)
        assert not info.sealed  # saving and computing never seals by itself
    assert page_of.client.post(done["Location"], {"revision": info.header.revision}).status_code == 302
    page = page_of("assessment", draft.header.sysid)
    rows = {str(row["label"]): row for row in page.context["measure_rows"]}
    assert rows["Peso"]["change"] == "−2 kg" and "Novo plano" in page.content.decode()
    sheet = page_of.client.get(page.wsgi_request.path + "?print=1").content.decode()
    assert "2 kg a menos" in sheet and "Assinatura e carimbo" in sheet
    evolution = page_of("evolution_chart", chart.sysid)
    assert "2 kg a menos" in evolution.context["sentence"] and evolution.context["rows"][-1]["change"] == "Primeira"


def test_the_expenditure_page_previews_and_keeps_what_was_typed(clinic, chart_of, page_of):  # noqa: F811
    _patient, chart = chart_of()
    with clinic.as_user(clinic.a.nutritionist) as actor:
        draft = assess(actor, chart, 0, (("weight_kg", 71), ("height_cm", 175)), finalize=False)
    page = page_of("assessment_energy", draft.header.sysid)
    address = page.wsgi_request.path
    assert page.context["form"]["bmr_formula"].value() is None  # no formula comes chosen
    typed = {
        "revision": draft.header.revision,
        "bmr_formula": "bmr.mifflin_st_jeor",
        "activity_factor": "1.375",
        "activity_0": "walking_moderate",
        "minutes_0": "40",
        "days_0": "3",
        "target_kcal": "1800",
    }
    shown = page_of.client.post(address, {**typed, "action": "preview"})
    assert "Gasto total" in shown.content.decode() and "a menos" in shown.content.decode()
    more = page_of.client.post(address, {**typed, "action": "add_activity"})
    assert more.status_code == 200 and "activity_1" in more.context["form"].fields
    assert more.context["form"]["target_kcal"].value() == "1800"
    missing = page_of.client.post(address, {**typed, "activity_factor": ""})
    assert missing.status_code == 400 and "activity_factor" in missing.context["form"].errors
    assert page_of.client.post(address, typed).status_code == 302
    again = page_of("assessment_energy", draft.header.sysid)
    assert again.context["form"]["activity_0"].value() == "walking_moderate"
    assert again.context["result"].tee_kcal and again.context["form"]["activity_factor"].value() == "1.375"


def test_ending_a_pregnancy_asks_the_day_and_says_what_changes(clinic, chart_of, page_of):  # noqa: F811
    patient, chart = chart_of(sex="female")
    with clinic.as_user(clinic.a.nutritionist) as actor:
        started = PregnancyService().start(
            actor=actor,
            chart_id=chart.sysid,
            data=PregnancyInput(Decimal(61), Decimal(165), lmp_date=clinic_day() - timedelta(weeks=38)),
            idempotency_key="p",
        )
    assert "Encerrar acompanhamento" in page_of("pregnancy", chart.sysid).content.decode()
    page = page_of("pregnancy_end", chart.sysid)
    address, text = page.wsgi_request.path, page.content.decode()
    assert "Data do fim da gestação" in text and "Uma nova gestação abre outro acompanhamento" in text
    tomorrow = (clinic_day() + timedelta(days=1)).isoformat()
    refused = page_of.client.post(address, {"revision": started.revision, "ended_on": tomorrow})
    assert refused.status_code == 400 and "ended_on" in refused.context["form"].errors
    stale = page_of.client.post(address, {"revision": 99, "ended_on": clinic_day().isoformat()})
    assert stale.status_code == 302 and page_of("pregnancy_end", chart.sysid).status_code == 200
    birth = clinic_day() - timedelta(days=3)
    done = page_of.client.post(address, {"revision": started.revision, "ended_on": birth.isoformat()})
    assert done.status_code == 302 and str(patient.sysid) in done["Location"]
    with clinic.as_user(clinic.a.nutritionist) as actor:
        assert PregnancyService().active(actor=actor, chart_id=chart.sysid) is None
    assert client_for(clinic.a.reception).get(address).status_code == 404


def test_a_food_not_found_is_registered_and_included(clinic, chart_of, page_of):  # noqa: F811
    from applications.med_foods.service_api import FoodService

    _patient, chart = chart_of(sex="female")
    with clinic.as_user(clinic.a.admin) as admin:
        FoodService().setup(actor=admin, member_group_ids=(clinic.a.groups["professionals"],), idempotency_key="lib")
    opened = page_of.client.post(reverse("med_nutrition:survey_new", args=(clinic.a.pk, chart.sysid)))
    address = opened["Location"]
    page = page_of.client.get(address)
    info = page.context["info"]
    assert (
        info.header.reference_date == clinic_day() - timedelta(days=1)
        and "Nenhum alimento ainda" in page.content.decode()
    )
    found = page_of.client.post(address, {"action": "search", "term": "barra proteica", "meal": "Lanche da tarde"})
    assert "Nada encontrado com esse nome" in found.content.decode()
    typed = {
        "action": "register",
        "revision": info.header.revision,
        "meal": "Lanche da tarde",
        "new_name": "Barra proteica",
        "new_serving_grams": "40",
        "new_serving_label": "1 unidade",
        "new_servings": "1",
        "new_energy_kcal": "150",
        "new_protein_g": "12",
    }
    assert page_of.client.post(address, {**typed, "new_energy_kcal": ""}).status_code == 400
    assert page_of.client.post(address, typed).status_code == 302
    page = page_of.client.get(address)
    (group,) = page.context["groups"]
    assert (group["name"], group["kcal"]) == ("Lanche da tarde", "150 kcal")
    assert page.context["meal"] == "Lanche da tarde"  # stays chosen for the next food
    details = page_of.client.post(
        address,
        {
            "action": "details",
            "revision": page.context["info"].header.revision,
            "kind": "habitual_day",
            "reference_date": "",
            "lactating": "on",
        },
    )
    assert details.status_code == 302
    with clinic.as_user(clinic.a.nutritionist) as actor:
        saved = SurveyService().survey(actor=actor, survey_id=info.header.sysid)
    assert saved.header.kind == "habitual_day" and saved.life_stage == "lactation"
    confirm = page_of("survey_finalize", info.header.sysid)
    assert confirm.context["check_rows"][0]["value"] == "1, com 1 alimento"
