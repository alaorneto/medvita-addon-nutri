"""Pages of the clinical nutrition app: every read and write goes through the services (never a model).

Clinical pages answer ``Cache-Control: no-store``, never put the patient's name in the title, a URL
or a flash message, and record the clinical read in the chart's trail. Who does not read the
workspace or the chart gets 404.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

from django.contrib import messages
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseForbidden
from django.shortcuts import redirect, render
from django.urls import NoReverseMatch, reverse
from django.utils.translation import gettext
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound
from skeleton.web.views import tenant_page

from . import forms as nutrition_forms
from .calc.supplements import UNITS
from .models import DietaryPattern, Restriction, ScopeKind
from .service_api import NutritionService, ProfileInput, ScopeItemInput


def _service() -> NutritionService:
    return NutritionService()


def _manager(request: HttpRequest) -> bool:
    from skeleton.service_api.access import AccessService

    return "access.manage" in AccessService().capabilities(actor=request.user)


def _context(organization_id: UUID, **values: Any) -> dict[str, Any]:
    return {"organization_id": organization_id, **values}


def _workspace(request: HttpRequest) -> Any:
    try:
        return _service().workspace(actor=request.user)
    except NotFound:
        raise Http404 from None


@tenant_page()
def home(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    try:
        workspace = _service().workspace(actor=request.user)
    except NotFound:
        if not _manager(request):
            raise Http404 from None
        return render(request, "med_nutrition/home.html", _context(organization_id, workspace=None, manager=True))
    configure = _service().can_configure_scope(actor=request.user)
    version = _service().scope_version(actor=request.user)
    context = _context(
        organization_id,
        workspace=workspace,
        manager=_manager(request),
        can_configure_scope=configure,
        scope_pending=version.enabled_count == 0,
        scope=_service().my_scope(actor=request.user),
    )
    return render(request, "med_nutrition/home.html", context)


def _profile_initial(request: HttpRequest) -> dict[str, list[str]]:
    from skeleton.service_api.access import AccessService

    if request.method == "POST":
        return {}
    access = AccessService()
    initial = {}
    for field, profile_ids in nutrition_forms.SetupForm.profile_defaults.items():
        groups = (access.profile_group(actor=request.user, profile_id=profile_id) for profile_id in profile_ids)
        initial[field] = [str(group.sysid) for group in groups if group is not None]
    return initial


@tenant_page()
def setup_view(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    from skeleton.service_api.organizations import OrganizationService

    if not _manager(request):
        raise Http404
    groups = OrganizationService().groups(actor=request.user, page_size=100).items
    form = nutrition_forms.SetupForm(request.POST or None, groups=groups, initial=_profile_initial(request))
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            try:
                with transaction.atomic():
                    _service().setup(
                        actor=request.user,
                        member_group_ids=tuple(UUID(value) for value in form.cleaned_data["member_groups"]),
                        idempotency_key=f"page-setup-{organization_id}",
                    )
            except (NotFound, Forbidden):
                raise Http404 from None
            except InvalidInput as error:
                nutrition_forms.apply_service_errors(form, error)
            except Conflict:
                form.add_error(None, gettext("A nutrição clínica já foi configurada."))
            else:
                messages.success(request, gettext("Nutrição clínica configurada."))
                return redirect("med_nutrition:home", organization_id)
    return render(request, "med_nutrition/setup.html", _context(organization_id, form=form), status=status)


@require_GET
def setup_screen(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The entry of the card in Configurações → Apps: the setup keeps its own authorization."""
    return redirect("med_nutrition:setup", organization_id)


@never_cache
@tenant_page()
def settings_scope(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """What the nutritionist may prescribe and order (plan, section 22.5).

    Everyone who reads the workspace sees the list; only a nutritionist with an active council and
    ``apps.manage`` changes it. The server checks both on the POST (403 otherwise).
    """
    _workspace(request)
    service = _service()
    configure = service.can_configure_scope(actor=request.user)
    if request.method == "POST":
        if not configure:
            return HttpResponseForbidden(
                gettext("Só um nutricionista com conselho ativo e acesso de administração altera esta lista.")
            )
        if request.POST.get("action") in ("add_item", "toggle_item"):
            return _scope_custom_item(request, organization_id, service)
        chosen = tuple(tuple(value.split(":", 1)) for value in request.POST.getlist("enabled") if value.count(":") == 1)
        try:
            with transaction.atomic():
                service.set_scope(
                    actor=request.user,
                    enabled=chosen,
                    expected_token=request.POST.get("token", ""),
                    note=request.POST.get("note", "")[:300],
                )
        except Conflict:
            messages.error(request, gettext("A lista mudou enquanto você editava. Confira e salve de novo."))
        except InvalidInput:
            messages.error(request, gettext("Um item marcado não está mais na lista. Confira e salve de novo."))
        except Forbidden:
            return HttpResponseForbidden(
                gettext("Só um nutricionista com conselho ativo e acesso de administração altera esta lista.")
            )
        else:
            messages.success(request, gettext("Lista do nutricionista salva."))
        return redirect("med_nutrition:settings_scope", organization_id)
    items = service.scope_items(actor=request.user)
    labels = dict(ScopeKind.choices)
    groups: list[dict[str, Any]] = []
    for kind in ScopeKind.values:
        kind_items = [item for item in items if item.kind == kind and item.is_active]
        if kind_items:
            groups.append({"kind": kind, "label": labels[kind], "items": kind_items})
    categories = [(item.code, item.label) for item in items if item.kind == "supplement_category" and item.is_active]
    context = _context(
        organization_id,
        groups=groups,
        configure=configure,
        version=service.scope_version(actor=request.user),
        custom_items=[item for item in items if item.custom],
        custom_kinds=[(kind, labels[kind]) for kind in ("supplement_category", "ingredient", "phytotherapic")],
        categories=categories,
        units=UNITS,
    )
    return render(request, "med_nutrition/settings_scope.html", context)


def _posted_revision(request: HttpRequest) -> int:
    """The revision a form posted; a value that is not a number is a stale one (the service answers a conflict)."""
    value = request.POST.get("revision", "")
    return int(value) if value.isdigit() else -1


def _scope_custom_item(request: HttpRequest, organization_id: UUID, service: NutritionService) -> HttpResponse:
    """Add an item of the organization to the list, or (de)activate one (#89); the service authorizes."""
    try:
        with transaction.atomic():
            if request.POST["action"] == "toggle_item":
                service.set_scope_item_active(
                    actor=request.user,
                    item_id=request.POST.get("item_id", ""),
                    active=request.POST.get("active") == "1",
                    expected_revision=_posted_revision(request),
                )
                messages.success(request, gettext("Item próprio atualizado."))
            else:
                service.add_scope_item(
                    actor=request.user,
                    data=ScopeItemInput(
                        kind=request.POST.get("kind", ""),
                        label=request.POST.get("label", ""),
                        group=request.POST.get("group", "")[:120],
                        reference=request.POST.get("reference", "")[:300],
                        category=request.POST.get("category", ""),
                        unit=request.POST.get("unit", ""),
                        daily_min=request.POST.get("daily_min", "") or None,
                        daily_max=request.POST.get("daily_max", "") or None,
                    ),
                    idempotency_key=request.POST.get("idempotency_key", "") or uuid4().hex,
                )
                messages.success(request, gettext("Item próprio incluído. Marque-o na lista para liberá-lo."))
    except Forbidden:
        return HttpResponseForbidden(
            gettext("Só um nutricionista com conselho ativo e acesso de administração altera esta lista.")
        )
    except InvalidInput as error:
        for problems in error.errors.values():
            for problem in problems:
                messages.error(request, problem)
    except (Conflict, NotFound):
        messages.error(request, gettext("O item mudou enquanto você editava. Confira e tente de novo."))
    return redirect("med_nutrition:settings_scope", organization_id)


VALIDATION_DENIED = "Só um profissional com conselho ativo (CRN ou CRM) e acesso de administração valida."


@never_cache
@tenant_page()
def settings_validation(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The formulas, reference data and food tables, and which the organization validated (G1, 2026-12-15).

    Everyone who reaches the page sees the list; only a professional with an active CRN or CRM and
    ``apps.manage`` validates or revokes. The server checks both on the POST (403 otherwise).
    """
    _workspace(request)
    service = _service()
    configure = service.can_validate(actor=request.user)
    if request.method == "POST":
        if not configure:
            return HttpResponseForbidden(gettext(VALIDATION_DENIED))
        try:
            with transaction.atomic():
                if request.POST.get("action") == "revoke":
                    service.revoke_validation(
                        actor=request.user,
                        validation_id=request.POST.get("validation_id", ""),
                        expected_revision=_posted_revision(request),
                    )
                    messages.success(request, gettext("Validação revogada."))
                else:
                    service.validate(
                        actor=request.user,
                        kind=request.POST.get("kind", ""),
                        code=request.POST.get("code", ""),
                        version=request.POST.get("version", ""),
                        fingerprint=request.POST.get("fingerprint", ""),
                        note=request.POST.get("note", "")[:300],
                    )
                    messages.success(request, gettext("Item validado pela organização."))
        except Forbidden:
            return HttpResponseForbidden(gettext(VALIDATION_DENIED))
        except (Conflict, InvalidInput, NotFound):
            messages.error(request, gettext("O item mudou enquanto você conferia. Confira e tente de novo."))
        return redirect("med_nutrition:settings_validation", organization_id)
    items = service.validation_items(actor=request.user)
    groups: dict[str, list[Any]] = {}
    for item in items:
        groups.setdefault(item.group, []).append(item)
    context = _context(
        organization_id,
        groups=[{"label": label, "items": rows} for label, rows in groups.items()],
        configure=configure,
        validated=sum(1 for item in items if item.validation),
        total=len(items),
    )
    return render(request, "med_nutrition/settings_validation.html", context)


# ------------------------------------------------------------------------------------ patient tab


def _tabs(request: HttpRequest, organization_id: UUID, patient_id: UUID) -> list[dict[str, Any]]:
    from applications.med_patients.service_api import PatientService

    tabs = []
    for tab in PatientService().page_tabs(actor=request.user, patient_id=patient_id):
        try:
            address = reverse(tab.url_name, args=(organization_id, patient_id))
        except NoReverseMatch:
            continue
        tabs.append(
            {"label": tab.label, "icon": tab.icon, "url": address, "current": tab.code == "med_nutrition.nutrition"}
        )
    return tabs


def _patient_page(request: HttpRequest, organization_id: UUID, patient_id: UUID) -> dict[str, Any]:
    from applications.med_patients.service_api import PatientService
    from applications.med_records.service_api import RecordsService

    _workspace(request)
    try:
        header = PatientService().header(actor=request.user, patient_id=patient_id)
    except NotFound:
        raise Http404 from None
    readable = RecordsService().archives(actor=request.user)
    if not readable:
        raise Http404
    archives = {item.sysid: item for item in readable}
    from . import policies

    # The same read as the header highlight and the tab's visible, kept for the request.
    charts = policies.patient_charts(actor=request.user, patient_id=patient_id)
    chosen = request.GET.get("archive") or request.POST.get("archive")
    chart = next((item for item in charts if str(item.archive_id) == chosen), charts[0] if charts else None)
    return _context(
        organization_id,
        patient_header=header,
        header_actions=[],
        tabs=_tabs(request, organization_id, patient_id),
        charts=[{"chart": item, "archive": archives.get(item.archive_id)} for item in charts],
        chart=chart,
        archive=archives.get(chart.archive_id) if chart else None,
    )


def _record_profile_read(request: HttpRequest, chart_id: UUID, profile_id: UUID) -> None:
    from .trail import record

    record(
        request.user,
        chart_id=chart_id,
        table="nutritionprofile",
        target_id=profile_id,
        via="page_med_nutrition_patient",
    )


@never_cache
@tenant_page()
def patient_section(request: HttpRequest, organization_id: UUID, patient_id: UUID) -> HttpResponse:
    context = _patient_page(request, organization_id, patient_id)
    chart = context["chart"]
    profile = None
    form = None
    if chart is not None:
        profile = _service().profile(actor=request.user, chart_id=chart.sysid)
        if profile is not None:
            _record_profile_read(request, chart.sysid, profile.sysid)
        workspace = _service().workspace(actor=request.user)
        if chart.writable and workspace.writable:
            initial = {}
            if profile is not None:
                initial = {
                    "dietary_pattern": profile.dietary_pattern,
                    "restrictions": list(profile.restrictions),
                    "intolerances": profile.intolerances,
                    "preferences": profile.preferences,
                    "goal": profile.goal,
                }
            form = nutrition_forms.ProfileForm(initial=initial)
    assessments = ()
    if chart is not None:
        from .service_api import AssessmentService

        assessments = AssessmentService().assessments(actor=request.user, chart_id=chart.sysid)
    surveys = ()
    if chart is not None:
        from .service_api import SurveyService

        surveys = SurveyService().surveys(actor=request.user, chart_id=chart.sysid)
    plans = ()
    if chart is not None:
        from .service_api import PlanService

        plans = PlanService().plans(actor=request.user, chart_id=chart.sysid)
    prescriptions = ()
    if chart is not None:
        from .service_api import PrescriptionService

        prescriptions = PrescriptionService().prescriptions(actor=request.user, chart_id=chart.sysid)
    if chart is not None:
        from .trail import record

        # The lists show clinical content (weights, BMI, energy): one line per list, by its newest row.
        for rows, table in (
            (assessments, "assessment"),
            (surveys, "dietarysurvey"),
            (plans, "mealplan"),
            (prescriptions, "supplementprescription"),
        ):
            if rows:
                record(
                    request.user,
                    chart_id=chart.sysid,
                    table=table,
                    target_id=rows[0].sysid,
                    via="page_med_nutrition_patient_section",
                )
    context.update(
        assessments=assessments,
        surveys=surveys,
        plans=plans,
        prescriptions=prescriptions,
        can_assess=form is not None,
        profile=profile,
        profile_form=form,
        pattern_label=DietaryPattern(profile.dietary_pattern).label if profile else "",
        restriction_labels=[Restriction(code).label for code in profile.restrictions] if profile else [],
    )
    return render(request, "med_nutrition/patient_section.html", context)


@never_cache
@require_POST
@tenant_page()
def profile_save(request: HttpRequest, organization_id: UUID, patient_id: UUID, chart_id: UUID) -> HttpResponse:
    form = nutrition_forms.ProfileForm(request.POST)
    address = reverse("med_nutrition:patient_section", args=(organization_id, patient_id))
    if not form.is_valid():
        messages.error(request, gettext("Confira os campos do perfil nutricional."))
        return redirect(address)
    revision = request.POST.get("revision") or None
    data = ProfileInput(
        dietary_pattern=form.cleaned_data["dietary_pattern"],
        restrictions=tuple(form.cleaned_data["restrictions"]),
        intolerances=form.cleaned_data["intolerances"],
        preferences=form.cleaned_data["preferences"],
        goal=form.cleaned_data["goal"],
    )
    try:
        with transaction.atomic():
            profile = _service().update_profile(
                actor=request.user,
                chart_id=chart_id,
                data=data,
                expected_revision=int(revision) if revision and revision.isdigit() else None,
            )
    except NotFound:
        raise Http404 from None
    except Forbidden:
        raise Http404 from None
    except Conflict:
        messages.error(request, gettext("Outra pessoa alterou o perfil nutricional. Confira e salve de novo."))
    except InvalidInput:
        messages.error(request, gettext("Confira os campos do perfil nutricional."))
    else:
        if profile.patient_id != patient_id:
            raise Http404
        messages.success(request, gettext("Perfil nutricional salvo."))
    return redirect(f"{address}?archive={request.POST.get('archive', '')}")


@require_POST
@tenant_page()
def templates_create(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    _workspace(request)
    try:
        with transaction.atomic():
            _service().create_templates(actor=request.user, idempotency_key="page-templates")
    except (NotFound, Forbidden, InvalidInput):
        messages.error(request, gettext("Para criar os modelos, você precisa escrever num prontuário da clínica."))
    else:
        messages.success(request, gettext("Modelos de atendimento de nutrologia e nutrição criados no prontuário."))
    return redirect("med_nutrition:home", organization_id)
