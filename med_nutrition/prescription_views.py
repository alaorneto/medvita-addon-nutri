"""Pages of the supplement catalog (#40) and of the prescriptions (#41, #105).

What the actor may not prescribe never shows as a choice: products and ingredients out of the council
scope are left out of the forms, and the service refuses them anyway. A new prescription opens its draft at
once, in the current training phase; a template is applied inside the editor. Clinical pages answer
``no-store`` and never carry the patient's name in the title or the URL.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

from django.contrib import messages
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext, ngettext
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from applications.med_patients.service_api import clinic_page, clinic_today
from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound
from skeleton.web.views import tenant_page

from . import comparison
from .clinical_page import author, chart_writable, frame, practice
from .models import PrescriptionTemplate
from .plan_forms import apply_errors
from .prescription_forms import (
    GuidanceForm,
    ItemForm,
    PrescriptionTemplateForm,
    ProductForm,
    ingredients_text,
)
from .service_api import (
    NutritionService,
    PeriodizationService,
    PrescriptionService,
    ProductInput,
    ProductService,
)
from .situation import phases
from .template_views import library_tabs


def _revision(request: HttpRequest) -> int:
    value = request.POST.get("revision", "")
    return int(value) if value.isdigit() else 0


def _stale() -> str:
    return gettext("A prescrição mudou enquanto você editava. Confira e repita.")


def _all_categories(request: HttpRequest) -> list[tuple[str, str]]:
    """The supplement categories of the package's list and the organization's active ones (#89), by label."""
    items = NutritionService().scope_items(actor=request.user)
    rows = [(item.code, item.label) for item in items if item.kind == "supplement_category" and item.is_active]
    return sorted(rows, key=lambda row: row[1])


def _categories(request: HttpRequest, scope: Any) -> list[tuple[str, str]]:
    """The supplement categories the actor may use, plus "Injetável" for a physician."""
    rows = _all_categories(request)
    found = [(code, label) for code, label in rows if scope.active and scope.allows("supplement_category", code)]
    if scope.injectables:
        found.append(("injectable", gettext("Injetável")))
    return found


def _skipped(request: HttpRequest, count: int) -> None:
    if count:
        messages.warning(
            request,
            ngettext(
                "%(count)s item ficou de fora: você não pode prescrevê-lo.",
                "%(count)s itens ficaram de fora: você não pode prescrevê-los.",
                count,
            )
            % {"count": count},
        )


# ---------------------------------------------------------------------------------------------- catalog


@never_cache
@tenant_page()
def products(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    service = ProductService()
    try:
        ingredients = service.ingredients(actor=request.user)
        writable = NutritionService().workspace(actor=request.user).writable
    except NotFound:
        raise Http404 from None
    categories = [*_all_categories(request), ("injectable", gettext("Injetável"))]
    form = ProductForm(request.POST or None, ingredients=ingredients, categories=categories)
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            try:
                with transaction.atomic():
                    service.create(actor=request.user, data=form.data_input(), idempotency_key=uuid4().hex)
            except InvalidInput as error:
                apply_errors(form, error.errors)
            except (NotFound, Forbidden):
                raise Http404 from None
            else:
                messages.success(request, gettext("Produto incluído no catálogo."))
                return redirect("med_nutrition:products", organization_id)
    names, labels = {item.code: item.name for item in ingredients}, dict(categories)
    return render(
        request,
        "med_nutrition/products.html",
        {
            "organization_id": organization_id,
            "tabs": library_tabs(request, organization_id, "med_nutrition.products"),
            "writable": writable,
            "rows": [
                {
                    "item": item,
                    "category": labels.get(item.category, item.category),
                    "ingredients": ingredients_text(item.ingredients, names, item.unit_label),
                }
                for item in service.products(actor=request.user, include_inactive=True)
            ],
            "form": form,
        },
        status=status,
    )


@never_cache
@require_POST
@tenant_page()
def product_toggle(request: HttpRequest, organization_id: UUID, product_id: UUID) -> HttpResponse:
    service = ProductService()
    found = next(
        (item for item in service.products(actor=request.user, include_inactive=True) if item.sysid == product_id), None
    )
    if found is None:
        raise Http404
    try:
        with transaction.atomic():
            service.update(
                actor=request.user,
                product_id=product_id,
                data=ProductInput(
                    found.name, found.kind, found.category, found.ingredients, found.unit_label, found.default_route
                ),
                is_active=not found.is_active,
                expected_revision=_revision(request),
            )
    except (InvalidInput, Conflict):
        messages.error(request, gettext("O produto mudou enquanto você editava."))
    except (NotFound, Forbidden):
        raise Http404 from None
    else:
        messages.success(
            request, gettext("Produto fora de uso.") if found.is_active else gettext("Produto de volta ao uso.")
        )
    return redirect("med_nutrition:products", organization_id)


# ---------------------------------------------------------------------------------------------- prescription


@never_cache
@clinic_page()
def prescription_new(request: HttpRequest, organization_id: UUID, chart_id: UUID) -> HttpResponse:
    """Open the draft at once, in the phase asked for or the current one.

    The address used to be a form of its own: opened without a POST it goes back to the patient's nutrition."""
    try:
        _writable, patient_id = chart_writable(request, chart_id)
        if request.method != "POST":
            return redirect("med_nutrition:patient_section", organization_id, patient_id)
        phase = request.POST.get("training_phase", "")
        if phase:
            phase_id = UUID(phase)
        else:
            cycles = PeriodizationService().periodizations(actor=request.user, chart_id=chart_id)
            current = phases(cycles, clinic_today(actor=request.user))[0]
            phase_id = current.sysid if current is not None else None
        with transaction.atomic():
            info = PrescriptionService().draft(
                actor=request.user, chart_id=chart_id, idempotency_key=uuid4().hex, training_phase_id=phase_id
            )
    except (NotFound, Forbidden, ValueError):
        raise Http404 from None
    return redirect("med_nutrition:prescription_edit", organization_id, info.header.sysid)


def _prescription(request: HttpRequest, prescription_id: UUID) -> Any:
    try:
        return PrescriptionService().prescription(actor=request.user, prescription_id=prescription_id)
    except NotFound:
        raise Http404 from None


def _frame(request: HttpRequest, organization_id: UUID, info: Any, *, title: str = "") -> dict[str, Any]:
    parents = ()
    here = reverse(
        "med_nutrition:prescription_edit" if info.writable else "med_nutrition:prescription",
        args=(organization_id, info.header.sysid),
    )
    if title:
        parents = ((gettext("Prescrição %(code)s") % {"code": info.header.code}, here),)
    return {
        **frame(
            request,
            organization_id,
            patient_id=info.header.patient_id,
            chart_id=info.header.chart_id,
            title=title or gettext("Prescrição de suplementos"),
            parents=parents,
        ),
        "info": info,
        "prescription_url": here,
        "section_url": reverse("med_nutrition:patient_section", args=(organization_id, info.header.patient_id)),
    }


def _item_rows(info: Any, names: dict[str, str]) -> list[dict[str, Any]]:
    """How each item is read on the screen and on the sheet: what a unit has and how it is taken."""
    alerted = {alert.item_id: alert.kind for alert in info.alerts}
    rows = []
    for item in info.items:
        amount = comparison.number(item.quantity)
        times = ngettext("%(count)s vez ao dia", "%(count)s vezes ao dia", item.times_per_day)
        parts = [f"{amount} {item.unit_label}", times % {"count": item.times_per_day}]
        if item.duration_days:
            parts.append(
                ngettext("por %(count)s dia", "por %(count)s dias", item.duration_days) % {"count": item.duration_days}
            )
        if item.route and item.route != "oral":
            parts.append(gettext("via %(route)s") % {"route": item.route})
        rows.append(
            {
                "item": item,
                "ingredients": ingredients_text(item.formula, names, item.unit_label),
                "posology": ", ".join(parts),
                "alert": alerted.get(item.sysid, ""),
            }
        )
    return rows


def _alert_lines(info: Any) -> list[str]:
    """One sentence for each dose out of bounds: how much a day and the limit that was crossed."""
    from .prescriptions import dose_text

    texts = {
        "above_range": gettext("%(name)s: %(daily)s por dia. O máximo definido pela clínica é %(limit)s."),
        "below_range": gettext("%(name)s: %(daily)s por dia. O mínimo definido pela clínica é %(limit)s."),
    }
    default = gettext("%(name)s: %(daily)s por dia. O limite para a idade é %(limit)s.")
    return [
        texts.get(alert.kind, default)
        % {
            "name": alert.name,
            "daily": dose_text(alert.ingredient, alert.daily, alert.unit),
            "limit": dose_text(alert.ingredient, alert.ul, alert.unit),
        }
        for alert in info.alerts
    ]


def _to_check(request: HttpRequest, organization_id: UUID, info: Any) -> list[dict[str, str]]:
    """The side of the editor: the training phase and the last prescription issued (the allergies are at the top)."""
    rows = []
    chart_id = info.header.chart_id
    if info.training_phase_id is not None:
        cycles = PeriodizationService().periodizations(actor=request.user, chart_id=chart_id)
        phase = next((row for cycle in cycles for row in cycle.phases if row.sysid == info.training_phase_id), None)
        if phase is not None:
            until = _day(phase.ends_on)
            rows.append(
                {
                    "label": gettext("Fase de treino"),
                    "value": gettext("%(name)s, até %(day)s") % {"name": phase.label, "day": until},
                }
            )
    issued = (
        item
        for item in PrescriptionService().prescriptions(actor=request.user, chart_id=chart_id)
        if item.issued_at is not None and item.sysid != info.header.sysid
    )
    last = next(issued, None)
    row = {"label": gettext("Última prescrição"), "value": gettext("Nenhuma")}
    if last is not None:
        row.update(
            value=", ".join(last.item_names) or last.code,
            detail=gettext("%(code)s, de %(day)s") % {"code": last.code, "day": _day(last.issued_at)},
            url=reverse("med_nutrition:prescription", args=(organization_id, last.sysid)),
        )
    return [*rows, row]


def _day(value: Any) -> str:
    from .assessment_views import _date

    return _date(value)


@never_cache
@clinic_page()
def prescription_edit(request: HttpRequest, organization_id: UUID, prescription_id: UUID) -> HttpResponse:
    """The draft on one page. ``?item=`` opens an item to correct (only its sysid); ``?template=1``, the templates."""
    service = PrescriptionService()
    info = _prescription(request, prescription_id)
    if not info.writable:
        return redirect("med_nutrition:prescription", organization_id, prescription_id)
    everything = ProductService().ingredients(actor=request.user)
    names = {item.code: item.name for item in everything}
    scope = NutritionService().my_scope(actor=request.user)
    action = request.POST.get("action", "")
    wanted = request.POST.get("item_id") or request.GET.get("item")
    item = next((row for row in info.items if str(row.sysid) == wanted), None) if action != "add" else None
    form = ItemForm(
        request.POST if action in ("add", "save") else None,
        products=[row for row in ProductService().products(actor=request.user) if row.allowed],
        ingredients=[row for row in everything if row.allowed],
        categories=_categories(request, scope),
        names=names,
        item=item,
    )
    guidance = GuidanceForm(
        request.POST if action == "guidance" else None, initial={"patient_guidance": info.patient_guidance}
    )
    base = {"actor": request.user, "prescription_id": prescription_id, "expected_revision": _revision(request)}
    status = 200
    if request.method == "POST":
        status, done = 400, ""
        try:
            with transaction.atomic():
                if action == "add" and form.is_valid():
                    service.add_item(**base, data=form.data_input())
                    done = gettext("Item incluído.")
                elif action == "save" and item is not None and form.is_valid():
                    service.update_item(**base, item_id=item.sysid, data=form.data_input())
                    done = gettext("Item corrigido.")
                elif action == "remove":
                    service.remove_item(**base, item_id=UUID(request.POST.get("item_id", "")))
                    done = gettext("Item retirado.")
                elif action == "template":
                    applied = service.apply_template(**base, template_id=UUID(request.POST.get("template_id", "")))
                    _skipped(request, applied.skipped)
                    done = gettext("Itens do modelo incluídos.")
                elif action == "guidance" and guidance.is_valid():
                    service.set_guidance(**base, patient_guidance=guidance.cleaned_data["patient_guidance"])
                    done = gettext("Orientações salvas.")
        except InvalidInput as error:
            apply_errors(form, error.errors)
        except Forbidden as error:
            if error.code != "council_scope":
                raise Http404 from None
            form.add_error(None, str(error))
        except Conflict as error:
            messages.error(request, _stale() if error.code == "stale_revision" else str(error))
            return redirect("med_nutrition:prescription_edit", organization_id, prescription_id)
        except (NotFound, ValueError):
            raise Http404 from None
        if done:
            messages.success(request, done)
            return redirect("med_nutrition:prescription_edit", organization_id, prescription_id)
    templates = service.templates(actor=request.user)
    protocols = dict(PrescriptionTemplate.Protocol.choices)
    return render(
        request,
        "med_nutrition/prescription_edit.html",
        {
            **_frame(request, organization_id, info),
            "rows": _item_rows(info, names),
            "alert_lines": _alert_lines(info),
            "scope": scope,
            "form": form,
            "editing": item,
            "guidance": guidance,
            "has_templates": bool(templates),
            "templates": [
                {
                    "item": row,
                    "detail": " · ".join(
                        (
                            str(protocols.get(row.protocol, row.protocol)),
                            ngettext("%(count)s item", "%(count)s itens", row.item_count) % {"count": row.item_count},
                            gettext("pessoal") if row.personal else gettext("da clínica"),
                        )
                    ),
                }
                for row in (templates if request.GET.get("template") == "1" else ())
            ],
            "to_check": _to_check(request, organization_id, info),
            "consequences": [
                gettext("A prescrição vira documento do prontuário, com o seu nome e o %(council)s, e não muda mais.")
                % {"council": scope.council_label or gettext("conselho")}
            ],
        },
        status=status,
    )


@never_cache
@clinic_page()
def prescription_view(request: HttpRequest, organization_id: UUID, prescription_id: UUID) -> HttpResponse:
    info = _prescription(request, prescription_id)
    try:
        names = {item.code: item.name for item in ProductService().ingredients(actor=request.user)}
    except NotFound:
        names = {}
    context: dict[str, Any] = {
        "organization_id": organization_id,
        "info": info,
        "rows": _item_rows(info, names),
        "author": author(request, info.header.author_id) or info.council_label,
    }
    if request.GET.get("print") == "1":
        from applications.med_patients.service_api import PatientService

        try:
            context["patient"] = PatientService().header(actor=request.user, patient_id=info.header.patient_id)
        except NotFound:
            context["patient"] = None
        context["practice"] = practice(request)
        return render(request, "med_nutrition/prescription_print.html", context)
    return render(
        request,
        "med_nutrition/prescription.html",
        {
            **context,
            **_frame(request, organization_id, info),
            "alert_lines": _alert_lines(info),
            "writable": chart_writable(request, info.header.chart_id)[0],
        },
    )


@never_cache
@clinic_page()
def prescription_template(request: HttpRequest, organization_id: UUID, prescription_id: UUID) -> HttpResponse:
    """Save the items and how they are taken as a template; nothing of the patient goes with them."""
    info = _prescription(request, prescription_id)
    form = PrescriptionTemplateForm(request.POST or None)
    status = 200
    if request.method == "POST":
        status = 400
        if form.is_valid():
            try:
                with transaction.atomic():
                    PrescriptionService().create_template(
                        actor=request.user,
                        prescription_id=prescription_id,
                        name=form.cleaned_data["name"],
                        protocol=form.cleaned_data["protocol"],
                        personal=form.cleaned_data["owner"] == "me",
                        idempotency_key=uuid4().hex,
                    )
            except InvalidInput as error:
                apply_errors(form, error.errors)
            except (NotFound, Forbidden):
                raise Http404 from None
            else:
                messages.success(request, gettext("Modelo salvo. Ele aparece em Usar um modelo."))
                return redirect("med_nutrition:prescription", organization_id, prescription_id)
    return render(
        request,
        "med_nutrition/prescription_template.html",
        {**_frame(request, organization_id, info, title=gettext("Salvar como modelo")), "form": form},
        status=status,
    )


@never_cache
@require_POST
@tenant_page()
def prescription_command(request: HttpRequest, organization_id: UUID, prescription_id: UUID) -> HttpResponse:
    """Issue the draft, or start a new one from an issued prescription."""
    service = PrescriptionService()
    action = request.POST.get("action", "")
    try:
        with transaction.atomic():
            if action == "issue":
                service.issue(
                    actor=request.user,
                    prescription_id=prescription_id,
                    acknowledge_alerts=request.POST.get("acknowledge") == "1",
                    expected_revision=_revision(request),
                )
                messages.success(request, gettext("Prescrição emitida no prontuário."))
            elif action == "copy":
                info = service.supersede(
                    actor=request.user, prescription_id=prescription_id, idempotency_key=uuid4().hex
                )
                _skipped(request, info.skipped)
                return redirect("med_nutrition:prescription_edit", organization_id, info.header.sysid)
            else:
                raise Http404
    except Forbidden as error:
        if error.code != "council_scope":
            raise Http404 from None
        messages.error(request, str(error))
    except Conflict as error:
        messages.error(request, _stale() if error.code == "stale_revision" else str(error))
        return redirect(
            "med_nutrition:prescription_edit" if error.code != "issued" else "med_nutrition:prescription",
            organization_id,
            prescription_id,
        )
    except NotFound:
        raise Http404 from None
    return redirect("med_nutrition:prescription", organization_id, prescription_id)
