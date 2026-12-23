"""What the clinical nutrition app registers in the Medvita Core's rule registries, in ``ready()``.

The timeline, the data subject report, the retention guard, the clinic setup step and the consent
purpose. Every provider authorizes through ``policies.py`` (workspace **and** chart); none shows
clinical content where the Core asks for a title.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from uuid import UUID

from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _

# RN-13 and Lei 13.787/2018: the chart is kept for 20 years after the last entry; the same constant
# as the Medvita Core's own guard (the leap days are on the conservative side).
RETENTION = timedelta(days=366 * 20)


def _profiles_of(actor: Any, patient_id: UUID) -> Any:
    from .models import NutritionProfile
    from .policies import clinical_queryset

    return clinical_queryset(NutritionProfile, actor=actor, action="read").filter(patient_id=patient_id)


def timeline(*, actor: Any, patient_id: UUID, before: Any, limit: int) -> tuple[Any, ...]:
    """The nutrition entries of the patient's timeline: titles only, never content."""
    from applications.med_patients.service_api import TimelineEntry

    rows = _profiles_of(actor, patient_id)
    if before is not None:
        rows = rows.filter(last_entry_at__lte=before)
    return tuple(
        TimelineEntry(
            at=row.last_entry_at,
            source="med_nutrition.timeline",
            kind="nutrition_profile",
            title=gettext("Perfil nutricional atualizado"),
            url_name="med_nutrition:patient_section",
            url_args=("patient_id",),
        )
        for row in rows.order_by("-last_entry_at")[:limit]
    )


def data_report(*, actor: Any, patient_id: UUID) -> tuple[tuple[str, str], ...]:
    """The section of the data subject report (LGPD): what the app keeps and since when, never the content."""
    from django.utils import formats

    rows = list(_profiles_of(actor, patient_id).order_by("last_entry_at"))
    if not rows:
        return ()
    return (
        (gettext("Perfil nutricional"), gettext("%(count)s registro(s)") % {"count": len(rows)}),
        (gettext("Último registro de nutrição"), formats.date_format(rows[-1].last_entry_at, "SHORT_DATE_FORMAT")),
    )


def retention_guard(*, patient_id: UUID, now: Any = None) -> str | None:
    """Veto deleting or anonymizing a patient with a nutrition record in the last 20 years (RN-13).

    It runs in the caller's organization context (the Core's privacy page) and reads only the dates.
    """
    from django.utils import timezone

    from .models import Assessment, DietarySurvey, NutritionProfile

    dates = [
        NutritionProfile.objects.filter(patient_id=patient_id)
        .order_by("-last_entry_at")
        .values_list("last_entry_at", flat=True)
        .first(),
        Assessment.objects.filter(patient_id=patient_id)
        .order_by("-assessed_at")
        .values_list("assessed_at", flat=True)
        .first(),
        DietarySurvey.objects.filter(patient_id=patient_id)
        .order_by("-surveyed_at")
        .values_list("surveyed_at", flat=True)
        .first(),
    ]
    latest = max((item for item in dates if item is not None), default=None)
    if latest is None:
        return None
    if (now or timezone.now()) - latest < RETENTION:
        return gettext("Há registros de nutrição clínica nos últimos 20 anos (guarda do prontuário).")
    return None


def _setup_done(*, actor: Any) -> bool:
    from .service_api import NutritionService

    return NutritionService().is_set_up(actor=actor)


def register() -> None:
    from applications.med_patients.service_api import (
        ConsentPurpose,
        SetupStep,
        register_consent_purpose,
        register_patient_data_provider,
        register_retention_guard,
        register_setup_step,
        register_timeline_provider,
    )
    from applications.med_records.service_api import register_pregnancy_status_provider

    from .service_api import pregnancy_status

    register_pregnancy_status_provider("med_nutrition.pregnancy", pregnancy_status)
    register_timeline_provider("med_nutrition.timeline", timeline)
    register_patient_data_provider("med_nutrition.data", data_report)
    register_retention_guard("med_nutrition.retention", retention_guard)
    register_setup_step(
        SetupStep("med_nutrition.setup", _("Nutrição clínica"), "med_nutrition:settings_access", _setup_done, 65)
    )
    register_consent_purpose(
        ConsentPurpose(
            "med_nutrition.patient_app",
            _("Envio do plano alimentar e orientações pelo app ou portal"),
            _("O paciente recebe o plano alimentar publicado e as orientações da nutrição no app ou no portal."),
        )
    )
