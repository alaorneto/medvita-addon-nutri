"""The settings of the clinical nutrition app: access, the nutritionist's list and the validation.

Every read and write goes through the services (never a model). Who does not read the workspace gets
404; the pages about a patient are in ``patient_views``, ``assessment_views`` and their neighbours.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

from django.contrib import messages
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseForbidden
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound
from skeleton.web.views import tenant_page

from . import forms as nutrition_forms
from .calc.supplements import UNITS
from .models import ScopeKind
from .service_api import NutritionService, ScopeItemInput


def _service() -> NutritionService:
    return NutritionService()


def _manager(request: HttpRequest) -> bool:
    from skeleton.service_api.access import AccessService

    return "access.manage" in AccessService().capabilities(actor=request.user)


def _context(organization_id: UUID, section: str = "", **values: Any) -> dict[str, Any]:
    return {"organization_id": organization_id, "settings_section": section, **values}


def _workspace(request: HttpRequest) -> Any:
    try:
        return _service().workspace(actor=request.user)
    except NotFound:
        raise Http404 from None


@tenant_page()
def home(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The menu item: the plan templates for who works with nutrition, the settings while there is no workspace."""
    try:
        _service().workspace(actor=request.user)
    except NotFound:
        if not _manager(request):
            raise Http404 from None
        return redirect("med_nutrition:settings", organization_id)
    return redirect("med_nutrition:templates", organization_id)


@require_GET
def setup_moved(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    return redirect("med_nutrition:settings_access", organization_id)


@require_GET
def setup_screen(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    return redirect("med_nutrition:settings", organization_id)


# ------------------------------------------------------------------------------- Configuração > Nutrição


def _groups(request: HttpRequest) -> tuple[Any, ...]:
    from skeleton.service_api.organizations import OrganizationService

    return OrganizationService().groups(actor=request.user, page_size=100).items


def _food_tables(request: HttpRequest) -> tuple[Any, ...] | None:
    """The loaded composition tables; ``None`` while the person reads no food library."""
    from applications.med_foods.service_api import FoodService

    try:
        return FoodService().sources(actor=request.user)
    except NotFound:
        return None


def _has_templates(request: HttpRequest) -> bool:
    """Whether the encounter templates of the specialty already are in an archive the person reads."""
    from applications.med_records.service_api import RecordsService

    from .sections import TEMPLATES

    names = {item.name for item in RecordsService().templates(actor=request.user, kind="encounter")}
    return {str(name) for name, _specialty in TEMPLATES} <= names


def _setting(title: str, detail: str, icon: str, state: str, label: str, url: str, **action: Any) -> dict[str, Any]:
    tones = {"todo": "danger", "partial": "warning"}
    return {
        "title": title,
        "detail": detail,
        "icon": icon,
        "tone": tones.get(state, ""),
        "badge": state,
        "badge_domain": "med_nutrition.setting",
        "action": {"label": label, "url": url, "subject": title, **action},
    }


@tenant_page()
def settings_overview(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """What the clinic still has to decide before using the app, then what is ready."""
    service = _service()

    def url(name: str) -> str:
        return reverse(name, args=(organization_id,))

    rows: list[dict[str, Any]] = []
    try:
        workspace = service.workspace(actor=request.user)
    except NotFound:
        workspace = None
    names = ""
    ready = service.is_set_up(actor=request.user)
    if ready and _manager(request):
        try:
            shared = set(service.access_groups(actor=request.user))
            names = ", ".join(group.name for group in _groups(request) if group.sysid in shared)
        except NotFound:
            names = ""
    rows.append(
        _setting(
            gettext("Quem usa"),
            (names or gettext("Só quem configurou"))
            if ready
            else gettext("Escolha os grupos que registram a nutrição dos pacientes."),
            "groups",
            "done" if ready else "todo",
            gettext("Alterar acesso") if ready else gettext("Definir acesso"),
            url("med_nutrition:settings_access"),
        )
    )
    if workspace is not None:
        enabled = service.scope_version(actor=request.user).enabled_count
        configure = service.can_configure_scope(actor=request.user)
        rows.append(
            _setting(
                gettext("Lista do nutricionista"),
                gettext("%(count)s itens liberados") % {"count": enabled}
                if enabled
                else gettext("Sem ela, o nutricionista não prescreve nem pede exames."),
                "files",
                "done" if enabled else "todo",
                gettext("Definir lista") if configure and not enabled else gettext("Ver lista"),
                url("med_nutrition:settings_scope"),
            )
        )
        items = service.validation_items(actor=request.user)
        checked = sum(1 for item in items if item.validation)
        rows.append(
            _setting(
                gettext("Validação das fórmulas"),
                gettext("%(checked)s de %(total)s conferidas por um profissional.")
                % {"checked": checked, "total": len(items)},
                "audit",
                "done" if checked == len(items) else "partial" if checked else "todo",
                gettext("Conferir"),
                url("med_nutrition:settings_validation"),
            )
        )
    tables = _food_tables(request)
    rows.append(
        _setting(
            gettext("Tabelas de alimentos"),
            ", ".join(f"{item.name} {item.version}" for item in tables)
            if tables
            else gettext("Sem uma tabela, o plano e o inquérito só têm os alimentos da clínica."),
            "tables",
            "done" if tables else "todo",
            gettext("Ver tabelas") if tables is not None else gettext("Definir acesso"),
            url("med_foods:settings" if tables is not None else "med_foods:settings_access"),
        )
    )
    if workspace is not None and not _has_templates(request):
        rows.append(
            _setting(
                gettext("Modelos de atendimento"),
                gettext("Cria no prontuário as consultas de nutrição e de nutrologia."),
                "documents",
                "optional",
                gettext("Criar modelos"),
                url("med_nutrition:templates_create"),
                method="post",
            )
        )
    context = _context(
        organization_id,
        "overview",
        pending=[row for row in rows if row["badge"] != "done"],
        done=[row for row in rows if row["badge"] == "done"],
    )
    return render(request, "med_nutrition/settings_overview.html", context)


def _profile_initial(request: HttpRequest) -> list[str]:
    """The clinical profiles come checked before the first save; the reception and the finance do not."""
    from skeleton.service_api.access import AccessService

    access = AccessService()
    found = (
        access.profile_group(actor=request.user, profile_id=profile_id)
        for profile_id in nutrition_forms.SetupForm.profile_defaults["member_groups"]
    )
    return [str(group.sysid) for group in found if group is not None]


@tenant_page()
def settings_access(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The groups that record nutrition: the first save makes the workspace, the next ones change who has it."""
    if not _manager(request):
        raise Http404
    service = _service()
    ready = service.is_set_up(actor=request.user)
    try:
        current = service.access_groups(actor=request.user) if ready else ()
    except NotFound:
        raise Http404 from None
    initial = [str(group) for group in current] if ready else _profile_initial(request)
    form = nutrition_forms.SetupForm(request.POST or None, groups=_groups(request), initial={"member_groups": initial})
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            chosen = tuple(UUID(value) for value in form.cleaned_data["member_groups"])
            try:
                with transaction.atomic():
                    if ready:
                        service.set_access_groups(
                            actor=request.user,
                            group_ids=chosen,
                            expected_group_ids=tuple(request.POST.get("shown", "").split()),
                        )
                    else:
                        service.setup(
                            actor=request.user,
                            member_group_ids=chosen,
                            idempotency_key=f"page-setup-{organization_id}",
                        )
            except (NotFound, Forbidden):
                raise Http404 from None
            except InvalidInput as error:
                nutrition_forms.apply_service_errors(form, error)
            except Conflict:
                messages.error(request, gettext("O acesso mudou enquanto você editava. Confira e salve de novo."))
                return redirect("med_nutrition:settings_access", organization_id)
            else:
                messages.success(request, gettext("Acesso à nutrição salvo."))
                return redirect("med_nutrition:settings", organization_id)
    context = _context(
        organization_id, "access", form=form, ready=ready, shown=" ".join(str(group) for group in current)
    )
    return render(request, "med_nutrition/settings_access.html", context, status=status)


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
        action = request.POST.get("action", "")
        if action == "toggle_item":
            return _toggle_scope_item(request, organization_id, service)
        if action == "add_item":
            return _add_scope_item(request, organization_id, service)
        if action in ("search", "preview"):
            return _scope_page(request, organization_id, service, configure)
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
    return _scope_page(request, organization_id, service, configure)


def _scope_page(
    request: HttpRequest,
    organization_id: UUID,
    service: NutritionService,
    configure: bool,
    *,
    form: Any = None,
    status: int = 200,
) -> HttpResponse:
    """The list as saved, or as marked so far when only the search changed: the search hides, it unmarks nothing."""
    from skeleton.service_api.text_search import match_text, parse_query

    searching = request.method == "POST" and request.POST.get("action") in ("search", "preview")
    marked = set(request.POST.getlist("enabled")) if searching else None
    term = request.POST.get("q", "")[:100].strip() if searching else ""
    query = parse_query(term) if term else None
    items = service.scope_items(actor=request.user)
    labels = dict(ScopeKind.choices)
    groups: list[dict[str, Any]] = []
    enabled = 0
    for kind in ScopeKind.values:
        rows = []
        for item in items:
            if item.kind != kind or not item.is_active:
                continue
            value = f"{item.kind}:{item.code}"
            checked = item.enabled if marked is None or not configure else value in marked
            enabled += checked
            shown = query is None or match_text(query, [item.label, item.group]).score > 0
            rows.append({"item": item, "value": value, "checked": checked, "shown": shown})
        if rows:
            groups.append({"label": labels[kind], "rows": rows, "shown": any(row["shown"] for row in rows)})
    if form is None and configure:
        form = _scope_item_form(None, items)
    context = _context(
        organization_id,
        "scope",
        groups=groups,
        configure=configure,
        enabled_count=enabled,
        term=term,
        nothing=bool(groups) and not any(group["shown"] for group in groups),
        version=service.scope_version(actor=request.user),
        custom_items=[{"item": item, "kind": labels[item.kind]} for item in items if item.custom],
        form=form,
    )
    return render(request, "med_nutrition/settings_scope.html", context, status=status)


def _scope_item_form(data: Any, items: Any) -> Any:
    categories = [(item.code, item.label) for item in items if item.kind == "supplement_category" and item.is_active]
    return nutrition_forms.ScopeItemForm(data, categories=categories, units=UNITS)


def _posted_revision(request: HttpRequest) -> int:
    """The revision a form posted; a value that is not a number is a stale one (the service answers a conflict)."""
    value = request.POST.get("revision", "")
    return int(value) if value.isdigit() else -1


def _scope_denied() -> HttpResponse:
    return HttpResponseForbidden(
        gettext("Só um nutricionista com conselho ativo e acesso de administração altera esta lista.")
    )


def _toggle_scope_item(request: HttpRequest, organization_id: UUID, service: NutritionService) -> HttpResponse:
    """(De)activate an item of the clinic (#89); the service authorizes."""
    try:
        with transaction.atomic():
            service.set_scope_item_active(
                actor=request.user,
                item_id=request.POST.get("item_id", ""),
                active=request.POST.get("active") == "1",
                expected_revision=_posted_revision(request),
            )
    except Forbidden:
        return _scope_denied()
    except (Conflict, InvalidInput, NotFound):
        messages.error(request, gettext("O item mudou enquanto você editava. Confira e tente de novo."))
    else:
        messages.success(request, gettext("Item próprio atualizado."))
    return redirect("med_nutrition:settings_scope", organization_id)


def _add_scope_item(request: HttpRequest, organization_id: UUID, service: NutritionService) -> HttpResponse:
    """Add an item of the clinic to the list (#89), not enabled; an error comes back beside its field."""
    form = _scope_item_form(request.POST, service.scope_items(actor=request.user))
    if form.is_valid():
        values = form.cleaned_data
        try:
            with transaction.atomic():
                service.add_scope_item(
                    actor=request.user,
                    data=ScopeItemInput(
                        kind=values["kind"],
                        label=values["label"],
                        reference=values["reference"],
                        category=values["category"],
                        unit=values["unit"],
                        daily_min=values["daily_min"] or None,
                        daily_max=values["daily_max"] or None,
                    ),
                    idempotency_key=request.POST.get("idempotency_key", "") or uuid4().hex,
                )
        except Forbidden:
            return _scope_denied()
        except NotFound:
            raise Http404 from None
        except InvalidInput as error:
            nutrition_forms.apply_service_errors(form, error)
        else:
            messages.success(request, gettext("Item próprio incluído. Marque-o na lista para liberá-lo."))
            return redirect("med_nutrition:settings_scope", organization_id)
    return _scope_page(request, organization_id, service, True, form=form, status=400)


VALIDATION_DENIED = "Só um profissional com conselho ativo (CRN ou CRM) e acesso de administração valida."


@never_cache
@tenant_page()
def settings_validation(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    """The formulas, reference data and food tables, and which the clinic validated (G1, 2026-12-15).

    Everyone who reaches the page sees the list; only a professional with an active CRN or CRM and
    ``apps.manage`` validates or revokes. The server checks both on the POST (403 otherwise).
    """
    _workspace(request)
    service = _service()
    configure = service.can_validate(actor=request.user)
    everything = request.GET.get("show") == "all"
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
                    messages.success(request, gettext("Item validado pela clínica."))
        except Forbidden:
            return HttpResponseForbidden(gettext(VALIDATION_DENIED))
        except (Conflict, InvalidInput, NotFound):
            messages.error(request, gettext("O item mudou enquanto você conferia. Confira e tente de novo."))
        return redirect(
            reverse("med_nutrition:settings_validation", args=(organization_id,)) + ("?show=all" * everything)
        )
    items = service.validation_items(actor=request.user)
    missing = [item for item in items if not item.validation]
    shown = items if everything else missing
    kinds = (
        (gettext("Fórmulas"), [item for item in shown if item.kind == "formula"]),
        (gettext("Tabelas e referências"), [item for item in shown if item.kind != "formula"]),
    )
    context = _context(
        organization_id,
        "validation",
        groups=[{"label": label, "items": rows} for label, rows in kinds if rows],
        configure=configure,
        validated=len(items) - len(missing),
        total=len(items),
        chips=[
            {"label": gettext("Falta validar"), "url": "?", "current": not everything, "count": len(missing)},
            {"label": gettext("Todos"), "url": "?show=all", "current": everything, "count": len(items)},
        ],
    )
    return render(request, "med_nutrition/settings_validation.html", context)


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
    return redirect("med_nutrition:settings", organization_id)
