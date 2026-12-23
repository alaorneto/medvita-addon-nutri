"""Training periodization (RF-34, #95): phases with the professional's targets, g/kg to grams and kcal, the new
plan and the prescription linked to a phase, and the denials."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.test import Client
from django.urls import reverse

from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound
from skeleton.testing.service_api import assert_service_contract

from ..calc.periodization import phase_targets
from ..service_api import (
    AssessmentService,
    PeriodizationService,
    PhaseInput,
    PlanService,
    PrescriptionService,
)
from .helpers import admin_trail, clinic_day, patient_with_chart, setup_workspace


def service():
    return PeriodizationService()


def test_service_contract():
    assert_service_contract(PeriodizationService)


def test_rf34_grams_and_kcal_from_g_per_kg():
    targets = phase_targets(
        Decimal("70.5"),
        target_kcal=3000,
        protein_g_per_kg=Decimal("1.8"),
        carbohydrate_g_per_kg=Decimal("6"),
        lipid_g_per_kg=Decimal("1"),
    )
    # 126.9 → 127 g, 423 g, 70.5 → 70 g (half to even); kcal: 126.9×4 + 423×4 + 70.5×9 = 2834.1.
    assert dict(targets.macros) == {"protein_g": 127, "carbohydrate_g": 423, "lipid_g": 70}
    assert (targets.macro_kcal, targets.target_kcal) == (2834, 3000)
    assert phase_targets(Decimal(60), protein_g_per_kg=Decimal(2)).macros == (("protein_g", 120),)
    with pytest.raises(ValueError):
        phase_targets(Decimal(0))


def _phase(days_from: int, days_to: int, **values):
    today = clinic_day()
    values.setdefault("label", "Base")
    values.setdefault("kind", "preparation")
    return PhaseInput(starts_on=today + timedelta(days=days_from), ends_on=today + timedelta(days=days_to), **values)


@pytest.fixture
def athlete(clinic):
    setup_workspace(clinic)
    setup_workspace(clinic, clinic.b)
    _patient, chart = patient_with_chart(clinic, birth_date=date(1995, 4, 4), sex="male")
    with clinic.as_user(clinic.a.nutritionist) as actor:
        assessment = AssessmentService().start(actor=actor, chart_id=chart.sysid, idempotency_key="a1")
        assessment = AssessmentService().set_measures(
            actor=actor,
            assessment_id=assessment.header.sysid,
            measures=(("weight_kg", Decimal("70")), ("height_cm", Decimal("178"))),
            expected_revision=assessment.header.revision,
        )
        AssessmentService().finalize(
            actor=actor, assessment_id=assessment.header.sysid, expected_revision=assessment.header.revision
        )
        info = service().create(actor=actor, chart_id=chart.sysid, title="Maratona de abril", idempotency_key="p1")
        info = service().add_phase(
            actor=actor,
            periodization_id=info.sysid,
            data=_phase(
                -10,
                20,
                target_kcal=3200,
                protein_g_per_kg=Decimal("1.6"),
                carbohydrate_g_per_kg=Decimal("7"),
                lipid_g_per_kg=Decimal("1.2"),
            ),
            expected_revision=info.revision,
        )
    return clinic, chart, info


def test_rf34_phases_with_targets_and_cas(athlete):
    clinic, chart, info = athlete
    with clinic.as_user(clinic.a.nutritionist) as actor:
        (current,) = info.phases
        assert current.current and current.protein_g_per_kg == Decimal("1.6")
        info = service().add_phase(
            actor=actor,
            periodization_id=info.sysid,
            data=_phase(21, 40, label="Competição", kind="competition", target_kcal=3500),
            expected_revision=info.revision,
        )
        assert [phase.label for phase in info.phases] == ["Base", "Competição"]
        with pytest.raises(InvalidInput) as crossing:
            service().add_phase(
                actor=actor, periodization_id=info.sysid, data=_phase(30, 50), expected_revision=info.revision
            )
        assert "starts_on" in crossing.value.errors
        with pytest.raises(Conflict):
            service().add_phase(actor=actor, periodization_id=info.sysid, data=_phase(60, 70), expected_revision=1)
        for values, field in (
            ({"protein_g_per_kg": Decimal(9)}, "protein_g_per_kg"),
            ({"target_kcal": 100}, "target_kcal"),
            ({"kind": "rest"}, "kind"),
            ({"label": ""}, "label"),
        ):
            with pytest.raises(InvalidInput) as refused:
                service().add_phase(
                    actor=actor,
                    periodization_id=info.sysid,
                    data=_phase(60, 70, **values),
                    expected_revision=info.revision,
                )
            assert field in refused.value.errors
        with pytest.raises(InvalidInput):
            service().add_phase(
                actor=actor,
                periodization_id=info.sysid,
                data=PhaseInput("X", "other", clinic_day(), clinic_day() - timedelta(days=1)),
                expected_revision=info.revision,
            )
        changed = service().update_phase(
            actor=actor,
            periodization_id=info.sysid,
            phase_id=info.phases[1].sysid,
            data=_phase(21, 45, label="Competição", kind="competition", target_kcal=3400),
            expected_revision=info.revision,
        )
        assert changed.phases[1].target_kcal == 3400
        removed = service().remove_phase(
            actor=actor, periodization_id=info.sysid, phase_id=info.phases[1].sysid, expected_revision=changed.revision
        )
        assert [phase.label for phase in removed.phases] == ["Base"]
        ended = service().set_active(
            actor=actor, periodization_id=info.sysid, active=False, expected_revision=removed.revision
        )
        assert not ended.is_active
        read = service().periodization(actor=actor, periodization_id=info.sysid)
        assert read.title == "Maratona de abril"
    rows = admin_trail(clinic, chart.sysid, page_size=100)
    assert ("page_med_nutrition_periodization", "med_nutrition.trainingperiodization") in {
        (row.via, row.target_table) for row in rows
    }


def test_rf34_a_plan_and_a_prescription_from_the_phase(athlete):
    clinic, chart, info = athlete
    phase = info.phases[0]
    with clinic.as_user(clinic.a.nutritionist) as actor:
        targets = service().phase_targets(actor=actor, phase_id=phase.sysid, chart_id=chart.sysid)
        assert dict(targets.macros) == {"protein_g": 112, "carbohydrate_g": 490, "lipid_g": 84}
        assert targets.weight_kg == Decimal("70") and targets.target_kcal == 3200
        plan = PlanService().draft(
            actor=actor,
            chart_id=chart.sysid,
            target_kcal=targets.target_kcal,
            target_macros=targets.macros,
            training_phase_id=phase.sysid,
            idempotency_key="plan",
        )
        assert plan.training_phase_id == phase.sysid
        prescription = PrescriptionService().draft(
            actor=actor, chart_id=chart.sysid, training_phase_id=phase.sysid, idempotency_key="rx"
        )
        assert prescription.training_phase_id == phase.sysid
    _other_patient, other = patient_with_chart(clinic, birth_date=date(1990, 1, 1), sex="female")
    with clinic.as_user(clinic.a.nutritionist) as actor:
        with pytest.raises(NotFound):
            PlanService().draft(actor=actor, chart_id=other.sysid, training_phase_id=phase.sysid, idempotency_key="x")
        with pytest.raises(NotFound):
            service().phase_targets(actor=actor, phase_id=phase.sysid, chart_id=other.sysid)
    client = Client()
    client.force_login(clinic.a.nutritionist)
    new = reverse("med_nutrition:plan_new", args=(clinic.a.pk, chart.sysid))
    page = client.get(new, {"phase": str(phase.sysid)})
    chosen = f"phase:{phase.sysid}"
    assert page.status_code == 200 and page.context["form"]["targets_from"].value() == chosen
    assert "3.200 kcal" in page.content.decode() and "112 g" in page.content.decode()
    created = client.post(new, {"start": "blank", "kind": "calculated", "targets_from": chosen})
    assert created.status_code == 302
    started = client.post(reverse("med_nutrition:prescription_new", args=(clinic.a.pk, chart.sysid)))
    assert started.status_code == 302
    with clinic.as_user(clinic.a.nutritionist) as actor:
        plan = PlanService().plan(actor=actor, plan_id=created["Location"].rstrip("/").split("/")[-2])
        opened = PrescriptionService().prescription(
            actor=actor, prescription_id=started["Location"].rstrip("/").split("/")[-2]
        )
    assert (plan.training_phase_id, plan.target_kcal, dict(plan.target_macros)["protein_g"]) == (phase.sysid, 3200, 112)
    assert opened.training_phase_id == phase.sysid  # the phase of today


def test_rf34_reception_and_organization_b_get_not_found(athlete):
    clinic, chart, info = athlete
    with clinic.as_user(clinic.a.reception) as actor:
        with pytest.raises(NotFound):
            service().periodization(actor=actor, periodization_id=info.sysid)
        with pytest.raises(NotFound):
            service().periodizations(actor=actor, chart_id=chart.sysid)
        with pytest.raises((NotFound, Forbidden)):
            service().create(actor=actor, chart_id=chart.sysid, title="X", idempotency_key="r")
    with clinic.as_user(clinic.b.nutritionist, clinic.org_b) as actor:
        for call in (
            lambda: service().periodization(actor=actor, periodization_id=info.sysid),
            lambda: service().add_phase(
                actor=actor, periodization_id=info.sysid, data=_phase(60, 70), expected_revision=info.revision
            ),
            lambda: service().phase_targets(actor=actor, phase_id=info.phases[0].sysid, chart_id=chart.sysid),
        ):
            with pytest.raises(NotFound):
                call()


def test_rf34_the_pages(athlete):
    clinic, chart, info = athlete
    client = Client()
    client.force_login(clinic.a.nutritionist)
    listing = client.get(reverse("med_nutrition:periodizations", args=(clinic.a.pk, chart.sysid)))
    assert listing.status_code == 200 and "Maratona de abril" in listing.content.decode()
    address = reverse("med_nutrition:periodization", args=(clinic.a.pk, info.sysid))
    page = client.get(address)
    text = page.content.decode()
    assert page.status_code == 200 and "Novo plano da fase Base" in text and "7 g/kg" in text and "70 kg" in text
    today = clinic_day()
    added = client.post(
        address,
        {
            "revision": page.context["info"].revision,
            "label": "Polimento",
            "kind": "specific",
            "starts_on": (today + timedelta(days=30)).isoformat(),
            "ends_on": (today + timedelta(days=40)).isoformat(),
            "protein_g_per_kg": "1,8",
        },
    )
    assert added.status_code == 302
    assert [phase.label for phase in client.get(address).context["info"].phases] == ["Base", "Polimento"]
    assert "A próxima, Polimento, começa em" in client.get(address).content.decode()
    end = reverse("med_nutrition:periodization_active", args=(clinic.a.pk, info.sysid))
    assert "Nenhuma fase conta mais como vigente" in client.get(end).content.decode()
    revision = client.get(address).context["info"].revision
    assert client.post(end, {"active": "0", "revision": revision}).status_code == 302
    assert "Reabrir periodização" in client.get(address).content.decode()
    client.force_login(clinic.a.reception)
    assert client.get(address).status_code == 404


@pytest.mark.usefixtures("steady_appearance")
def test_the_pages_read_the_same_for_one_cycle_and_for_many(athlete):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    clinic, chart, info = athlete
    client = Client()
    client.force_login(clinic.a.nutritionist)
    with clinic.as_user(clinic.a.nutritionist) as actor:
        draft = AssessmentService().start(actor=actor, chart_id=chart.sysid, idempotency_key="draft")
    addresses = [
        reverse("med_nutrition:periodizations", args=(clinic.a.pk, chart.sysid)),
        reverse("med_nutrition:plan_new", args=(clinic.a.pk, chart.sysid)),
        reverse("med_nutrition:assessment_energy", args=(clinic.a.pk, draft.header.sysid)),
    ]

    def statements():
        counts = []
        for address in addresses:
            client.get(address)
            with CaptureQueriesContext(connection) as captured:
                assert client.get(address).status_code == 200
            counts.append(len(captured))
        return counts

    before = statements()
    with clinic.as_user(clinic.a.nutritionist) as actor:
        for number in range(4):
            cycle = service().create(
                actor=actor, chart_id=chart.sysid, title=f"C{number}", idempotency_key=f"c{number}"
            )
            service().add_phase(
                actor=actor,
                periodization_id=cycle.sysid,
                data=_phase(100 + number * 10, 105 + number * 10),
                expected_revision=cycle.revision,
            )
            older = AssessmentService().start(actor=actor, chart_id=chart.sysid, idempotency_key=f"m{number}")
            older = AssessmentService().set_measures(
                actor=actor,
                assessment_id=older.header.sysid,
                measures=(("weight_kg", Decimal(71 + number)), ("height_cm", Decimal(178))),
                expected_revision=older.header.revision,
            )
            AssessmentService().finalize(
                actor=actor, assessment_id=older.header.sysid, expected_revision=older.header.revision
            )
    assert statements() == before


def test_who_only_reads_the_chart_sees_the_cycles_and_changes_none(athlete):
    """The workspace gives the change and the chart does not: the list opens, read-only (#112)."""
    from skeleton.service_api.access import AccessService

    from ..models import NutritionWorkspace

    clinic, chart, info = athlete
    with clinic.as_user(clinic.a.admin) as admin:
        workspace_id = NutritionWorkspace.objects.get(is_default=True).pk
        for table, record, actions in (
            ("med_records.archive", clinic.a.shared_archive, ("read",)),
            ("med_nutrition.nutritionworkspace", workspace_id, ("read", "update")),
        ):
            for action in actions:
                AccessService().grant_record_access(
                    actor=admin, table_key=table, record_id=record, action=action, group_id=clinic.a.groups["finance"]
                )
    with clinic.as_user(clinic.a.finance) as actor:
        (listed,) = service().periodizations(actor=actor, chart_id=chart.sysid)
    assert listed.sysid == info.sysid and not listed.writable
    client = Client()
    client.force_login(clinic.a.finance)
    tab = client.get(reverse("med_nutrition:patient_section", args=(clinic.org_a.pk, chart.patient_id)))
    assert tab.status_code == 200 and "Nova avaliação" not in tab.content.decode()
    with clinic.as_user(clinic.a.nutritionist) as actor:
        (own,) = service().periodizations(actor=actor, chart_id=chart.sysid)
    assert own.writable
