"""The "Nutrição" tab of a patient and the nutrition profile (#104).

Clinical pages answer ``Cache-Control: no-store``, never put the patient's name in the title, a URL or a
flash message, and record the clinical read in the chart's trail. Who does not read the workspace or
the chart gets 404.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from django.contrib import messages
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import NoReverseMatch, reverse
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache

from applications.med_patients.service_api import clinic_page, clinic_today
from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound

from . import comparison, policies
from .clinical_page import allergy_chips, chart_writable, frame, patient_tabs
from .forms import ProfileForm, apply_service_errors
from .models import DietaryPattern, Restriction
from .service_api import (
    AssessmentService,
    NutritionService,
    PeriodizationService,
    PhotoService,
    PlanService,
    PregnancyService,
    PrescriptionService,
    ProfileInput,
    SurveyService,
    keep_patient_status,
)
from .situation import Situation, phases, plan_states

SURVEY_KINDS = {
    "recall_24h": _("Recordatório de 24 horas"),
    "habitual_day": _("Dia alimentar habitual"),
    "ffq": _("Frequência alimentar"),
}


def _patient_page(request: HttpRequest, organization_id: UUID, patient_id: UUID) -> dict[str, Any]:
    """The patient's header and tabs with the chart to show: the one asked for, or the first the person reads."""
    from applications.med_patients.service_api import PatientService
    from applications.med_records.service_api import RecordsService

    try:
        NutritionService().workspace(actor=request.user)
        header = PatientService().header(actor=request.user, patient_id=patient_id)
    except NotFound:
        raise Http404 from None
    readable = RecordsService().archives(actor=request.user)
    if not readable:
        raise Http404
    archives = {item.sysid: item for item in readable}
    # The same read as the header highlight and the tab's visible, kept for the request.
    charts = policies.patient_charts(actor=request.user, patient_id=patient_id)
    chosen = request.GET.get("archive")
    chart = next((item for item in charts if str(item.archive_id) == chosen), charts[0] if charts else None)
    return {
        "organization_id": organization_id,
        "patient_header": header,
        "header_actions": [],
        "tabs": patient_tabs(request, organization_id, patient_id),
        "charts": [{"chart": item, "archive": archives.get(item.archive_id)} for item in charts],
        "chart": chart,
        "archive": archives.get(chart.archive_id) if chart else None,
    }


def _profile_card(profile: Any) -> list[dict[str, str]]:
    restrictions = ", ".join(str(Restriction(code).label) for code in profile.restrictions)
    rows = [{"label": gettext("Objetivo"), "value": profile.goal or "—"}]
    if profile.target_weight_kg is not None:
        rows.append({"label": gettext("Peso desejado"), "value": comparison.quantity(profile.target_weight_kg, "kg")})
    rows += [
        {"label": gettext("Padrão alimentar"), "value": str(DietaryPattern(profile.dietary_pattern).label)},
        {"label": gettext("Restrições"), "value": restrictions or gettext("Nenhuma")},
    ]
    if profile.intolerances:
        rows.append({"label": gettext("Intolerâncias"), "value": profile.intolerances})
    if profile.preferences:
        rows.append({"label": gettext("Preferências e aversões"), "value": profile.preferences})
    return rows


def _followups(organization_id: UUID, chart_id: UUID, *, photos: Any, phase: Any, pregnancy: Any) -> list[Any]:
    """The "Acompanhamento" list: what else is followed in the chart, each line saying where it stands."""
    from .assessment_views import _date

    days = sorted({photo.taken_on for photo in photos}, reverse=True)
    detail = gettext("Nenhuma foto")
    if days:
        count = gettext("1 data") if len(days) == 1 else gettext("%(count)s datas") % {"count": len(days)}
        detail = gettext("%(count)s · última em %(day)s") % {"count": count, "day": _date(days[0])}
    weeks = gettext("Nenhuma em acompanhamento")
    if pregnancy is not None:
        weeks = gettext("Em acompanhamento")
        if pregnancy.gestational_days is not None:
            weeks = gettext("%(weeks)s semanas") % {"weeks": pregnancy.gestational_days // 7}

    def row(title: str, detail: str, name: str) -> dict[str, str]:
        return {
            "title": title,
            "detail": detail,
            "url": reverse(f"med_nutrition:{name}", args=(organization_id, chart_id)),
        }

    return [
        row(gettext("Fotos de evolução"), detail, "photos"),
        row(
            gettext("Periodização do treino"),
            gettext("Fase %(name)s, até %(day)s") % {"name": phase.label, "day": _date(phase.ends_on)}
            if phase is not None
            else gettext("Nenhuma fase em andamento"),
            "periodizations",
        ),
        row(gettext("Gestação"), weeks, "pregnancy"),
    ]


def _record_reads(request: HttpRequest, chart_id: UUID, *lists: tuple[Any, str]) -> None:
    """The lists show clinical content (weights, BMI, energy): one line per list, by its newest row."""
    from .trail import record

    for rows, table in lists:
        if rows:
            record(
                request.user,
                chart_id=chart_id,
                table=table,
                target_id=rows[0].sysid,
                via="page_med_nutrition_patient_section",
            )


def _record_profile_read(request: HttpRequest, chart_id: UUID, profile: Any) -> None:
    from .trail import record

    if profile is not None:
        record(
            request.user,
            chart_id=chart_id,
            table="nutritionprofile",
            target_id=profile.sysid,
            via="page_med_nutrition_patient",
        )


@never_cache
@clinic_page()
def patient_section(request: HttpRequest, organization_id: UUID, patient_id: UUID) -> HttpResponse:
    """Where the person is now with the next step, then plans, assessments, surveys and prescriptions; on the
    first visit, only the nutrition profile."""
    context = _patient_page(request, organization_id, patient_id)
    chart = context["chart"]
    if chart is None:
        return render(request, "med_nutrition/patient_section.html", context)
    actor, chart_id = request.user, chart.sysid
    today = clinic_today(actor=actor)
    writable = bool(chart.writable and NutritionService().workspace(actor=actor).writable)
    profile = NutritionService().profile(actor=actor, chart_id=chart_id)
    _record_profile_read(request, chart_id, profile)
    assessments = AssessmentService().assessments(actor=actor, chart_id=chart_id)
    surveys = SurveyService().surveys(actor=actor, chart_id=chart_id)
    plans = PlanService().plans(actor=actor, chart_id=chart_id)
    prescriptions = PrescriptionService().prescriptions(actor=actor, chart_id=chart_id)
    pregnancy = PregnancyService().active(actor=actor, chart_id=chart_id)
    weighings: tuple[Any, ...] = ()
    if pregnancy is not None:
        weighings = PregnancyService().weighings(actor=actor, pregnancy_id=pregnancy.sysid)
    phase, next_phase = phases(PeriodizationService().periodizations(actor=actor, chart_id=chart_id), today)
    photos = PhotoService().photos(actor=actor, chart_id=chart_id)
    _record_reads(
        request,
        chart_id,
        (assessments, "assessment"),
        (surveys, "dietarysurvey"),
        (plans, "mealplan"),
        (prescriptions, "supplementprescription"),
        ((pregnancy,) if pregnancy is not None else (), "pregnancyfollowup"),
    )
    keep_patient_status(actor=actor, patient_id=patient_id, assessments=assessments, pregnancy=pregnancy, plans=plans)
    states = plan_states(plans, today)
    empty = not (assessments or surveys or plans or prescriptions or pregnancy)
    situation = Situation(
        organization_id=organization_id,
        chart_id=chart_id,
        actor_id=actor.pk,
        today=today,
        writable=writable,
        name=context["patient_header"].display_name,
        assessments=assessments,
        profile=profile,
        plan=next((item for item in plans if states[item.sysid] == "current"), None),
        pregnancy=pregnancy,
        weighings=weighings,
        phase=phase,
        next_phase=next_phase,
        chips=allergy_chips(request, chart_id),
        empty=empty,
    )
    context.update(
        panel=situation.panel(),
        empty=empty,
        writable=writable,
        assessment_rows=[
            {
                "item": item,
                "weight": comparison.quantity(item.weight_kg, "kg"),
                "bmi": comparison.number(item.bmi),
                "waist": comparison.quantity(item.waist_cm, "cm"),
                "fat": comparison.quantity(item.fat_percent, "%"),
            }
            for item in assessments
        ],
        survey_rows=[
            {
                "item": item,
                "kind": SURVEY_KINDS[item.kind],
                "energy": comparison.quantity(item.energy_kcal.quantize(1), "kcal")
                if item.energy_kcal is not None
                else "—",
            }
            for item in surveys
        ],
        plan_rows=[
            {
                "item": item,
                "state": states[item.sysid],
                "target": comparison.quantity(item.target_kcal, "kcal") if item.target_kcal else "—",
            }
            for item in plans
        ],
        prescriptions=prescriptions,
        profile=profile,
        profile_rows=_profile_card(profile) if profile is not None else [],
        followups=_followups(organization_id, chart_id, photos=photos, phase=phase, pregnancy=pregnancy),
        profile_form=ProfileForm(initial=_initial(profile)) if empty and writable and profile is None else None,
    )
    return render(request, "med_nutrition/patient_section.html", context)


def _initial(profile: Any) -> dict[str, Any]:
    if profile is None:
        return {}
    return {
        "dietary_pattern": profile.dietary_pattern,
        "restrictions": list(profile.restrictions),
        "intolerances": profile.intolerances,
        "preferences": profile.preferences,
        "goal": profile.goal,
        "target_weight_kg": profile.target_weight_kg,
    }


@never_cache
@clinic_page()
def profile(request: HttpRequest, organization_id: UUID, patient_id: UUID, chart_id: UUID) -> HttpResponse:
    """The nutrition profile, which every plan of the person follows, beside the allergies of the chart."""
    from applications.med_records.service_api import RecordsService

    try:
        writable, chart_patient = chart_writable(request, chart_id)
        current = NutritionService().profile(actor=request.user, chart_id=chart_id)
    except NotFound:
        raise Http404 from None
    if chart_patient != patient_id or not writable:
        raise Http404
    archive_id = policies.clinical_chart(actor=request.user, chart_id=chart_id).archive_id
    section = reverse("med_nutrition:patient_section", args=(organization_id, patient_id)) + f"?archive={archive_id}"
    form = ProfileForm(request.POST if request.method == "POST" else None, initial=_initial(current))
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            values = form.cleaned_data
            revision = request.POST.get("revision", "")
            try:
                with transaction.atomic():
                    NutritionService().update_profile(
                        actor=request.user,
                        chart_id=chart_id,
                        data=ProfileInput(
                            dietary_pattern=values["dietary_pattern"],
                            restrictions=tuple(values["restrictions"]),
                            intolerances=values["intolerances"],
                            preferences=values["preferences"],
                            goal=values["goal"],
                            target_weight_kg=values["target_weight_kg"],
                        ),
                        expected_revision=int(revision) if revision.isdigit() else None,
                    )
            except (NotFound, Forbidden):
                raise Http404 from None
            except Conflict:
                messages.error(request, gettext("Outra pessoa alterou o perfil nutricional. Confira e salve de novo."))
                return redirect("med_nutrition:profile", organization_id, patient_id, chart_id)
            except InvalidInput as error:
                apply_service_errors(form, error)
            else:
                messages.success(request, gettext("Perfil nutricional salvo."))
                return redirect(section)
    _record_profile_read(request, chart_id, current)
    try:
        add_allergy = reverse("med_records:list_add", args=(organization_id, chart_id, "allergy"))
    except NoReverseMatch:
        add_allergy = ""
    allergies = RecordsService().allergies(actor=request.user, chart_id=chart_id)
    return render(
        request,
        "med_nutrition/profile.html",
        {
            **frame(
                request,
                organization_id,
                patient_id=patient_id,
                chart_id=chart_id,
                title=gettext("Perfil nutricional"),
            ),
            "chart_id": chart_id,
            "form": form,
            "profile": current,
            "section_url": section,
            "allergies": [item for item in allergies if item.status == "active"],
            "add_allergy": add_allergy,
        },
        status=status,
    )
