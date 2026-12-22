"""The registries of the Medvita Core the app fills, the access profiles and the pages."""

from __future__ import annotations

from datetime import timedelta

from django.test import Client
from django.urls import reverse
from django.utils import timezone

from ..integration import RETENTION, data_report, retention_guard, timeline
from .helpers import patient_with_chart, save_profile, setup_workspace


def client_for(user):
    client = Client()
    client.force_login(user)
    return client


def test_retention_guard_vetoes_within_twenty_years(clinic):
    setup_workspace(clinic)
    patient, chart = patient_with_chart(clinic)
    with clinic.as_user(clinic.a.admin):
        assert retention_guard(patient_id=patient.sysid) is None
    profile = save_profile(clinic, clinic.a, clinic.a.nutritionist, chart.sysid)
    with clinic.as_user(clinic.a.admin):
        assert "20 anos" in retention_guard(patient_id=patient.sysid)
        later = profile.last_entry_at + RETENTION + timedelta(days=1)
        assert retention_guard(patient_id=patient.sysid, now=later) is None
    with clinic.as_user(clinic.b.admin, clinic.org_b):
        assert retention_guard(patient_id=patient.sysid) is None  # another organization sees no row


def test_the_privacy_page_of_the_core_refuses_to_anonymize(clinic):
    from applications.med_patients.service_api import PatientService

    setup_workspace(clinic)
    patient, chart = patient_with_chart(clinic)
    save_profile(clinic, clinic.a, clinic.a.nutritionist, chart.sysid)
    with clinic.as_user(clinic.a.admin) as admin:
        vetoes = PatientService().anonymization_vetoes(actor=admin, patient_id=patient.sysid)
    assert any("nutrição" in str(item).lower() for item in vetoes)


def test_timeline_and_data_report_show_dates_never_content(clinic, subtests):
    setup_workspace(clinic)
    patient, chart = patient_with_chart(clinic)
    save_profile(clinic, clinic.a, clinic.a.nutritionist, chart.sysid, goal="Segredo clínico")
    with subtests.test("professional"), clinic.as_user(clinic.a.nutritionist) as actor:
        (entry,) = timeline(actor=actor, patient_id=patient.sysid, before=None, limit=10)
        assert entry.title == "Perfil nutricional atualizado" and "Segredo" not in entry.title
        report = dict(data_report(actor=actor, patient_id=patient.sysid))
        assert report["Perfil nutricional"].startswith("1") and "Segredo" not in str(report)
        assert (
            timeline(actor=actor, patient_id=patient.sysid, before=timezone.now() - timedelta(days=1), limit=10) == ()
        )
    with subtests.test("reception"), clinic.as_user(clinic.a.reception) as actor:
        assert timeline(actor=actor, patient_id=patient.sysid, before=None, limit=10) == ()
        assert data_report(actor=actor, patient_id=patient.sysid) == ()


def test_setup_step_and_consent_purpose_are_registered(clinic):
    from applications.med_patients.service_api import PatientService

    with clinic.as_user(clinic.a.admin) as admin:
        steps = {step.code: step.done for step in PatientService().setup_steps(actor=admin)}
        assert steps["med_nutrition.setup"] is False and "med_foods.setup" in steps
    setup_workspace(clinic)
    with clinic.as_user(clinic.a.admin) as admin:
        steps = {step.code: step.done for step in PatientService().setup_steps(actor=admin)}
        assert steps["med_nutrition.setup"] is True
        purposes = {item.code for item in PatientService().consent_purposes(actor=admin)}
    assert "med_nutrition.patient_app" in purposes


def test_disabling_the_app_takes_back_its_contributions(clinic):
    from skeleton.service_api.access import AccessService

    with clinic.app_disabled("med_nutrition"):
        with clinic.as_user(clinic.a.admin) as admin:
            group = AccessService().profile_group(actor=admin, profile_id="med_nutrition.nutritionist")
        assert group is not None  # the group stays, with its people, for the reactivation


def test_pages_of_the_app(clinic, subtests):
    setup_workspace(clinic)
    patient, chart = patient_with_chart(clinic)
    section = reverse("med_nutrition:patient_section", args=(clinic.a.pk, patient.sysid))
    with subtests.test("home"):
        moved = client_for(clinic.a.nutritionist).get(reverse("med_nutrition:home", args=(clinic.a.pk,)))
        assert moved.status_code == 302 and moved["Location"].endswith("/plan-templates/")
        assert client_for(clinic.a.reception).get(reverse("med_nutrition:home", args=(clinic.a.pk,))).status_code == 404
    with subtests.test("patient tab"):
        page = client_for(clinic.a.nutritionist).get(section)
        assert page.status_code == 200 and page.context["profile_form"] is not None
        assert page["Cache-Control"].count("no-store") == 1
        assert patient.full_name.encode() not in page.content.split(b"</title>")[0]
        assert client_for(clinic.a.reception).get(section).status_code == 404
    with subtests.test("save the profile"):
        save = reverse("med_nutrition:profile", args=(clinic.a.pk, patient.sysid, chart.sysid))
        response = client_for(clinic.a.nutritionist).post(
            save,
            {
                "dietary_pattern": "vegan",
                "restrictions": ["gluten"],
                "goal": "Perder 5 kg",
                "archive": str(chart.archive_id),
            },
        )
        assert response.status_code == 302
        page = client_for(clinic.a.nutritionist).get(section)
        assert page.context["profile"].dietary_pattern == "vegan" and b"Perder 5 kg" in page.content
        stale = client_for(clinic.a.nutritionist).post(save, {"dietary_pattern": "omnivore", "revision": "99"})
        assert stale.status_code == 302
        assert client_for(clinic.a.reception).post(save, {"dietary_pattern": "omnivore"}).status_code == 404
    with subtests.test("appointment and draft entries lead to the tab"):
        from applications.med_records.service_api import RecordsService

        from .helpers import arrived_appointment

        appointment = arrived_appointment(clinic, clinic.a, patient.sysid)
        address = reverse("med_nutrition:appointment_assess", args=(clinic.a.pk, appointment.sysid))
        assert client_for(clinic.a.nutritionist).get(address).status_code == 405
        response = client_for(clinic.a.nutritionist).post(address)
        assert response.status_code == 302 and "/assessments/" in response["Location"]
        with clinic.as_user(clinic.a.nutritionist) as actor:
            encounter = RecordsService().start_encounter(actor=actor, chart_id=chart.sysid, idempotency_key="e1")
        response = client_for(clinic.a.nutritionist).post(
            reverse(
                "med_nutrition:draft_assess", args=(clinic.a.pk, patient.sysid, chart.sysid, encounter.header.sysid)
            )
        )
        assert response.status_code == 302 and response["Location"].endswith("/edit/")
    with subtests.test("the old address of the setup leads to the access"):
        page = client_for(clinic.a.admin).get(reverse("med_nutrition:setup", args=(clinic.a.pk,)), follow=True)
        assert page.context["form"]["member_groups"].value() == [str(clinic.a.groups["professionals"])]
