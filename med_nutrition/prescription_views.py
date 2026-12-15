"""Pages of the supplement catalog (#40) and of the prescriptions (#41).

What the actor may not prescribe never shows as a choice: products and ingredients out of the council
scope are left out of the forms, and the service refuses them anyway. Clinical pages answer
``no-store`` and never carry the patient's name in the title or the URL.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID, uuid4

from django.contrib import messages
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils.translation import gettext
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound, ServiceError
from skeleton.web.views import tenant_page

from .models import PrescriptionTemplate, SupplementProduct
from .service_api import (
    NutritionService,
    PrescriptionItemInput,
    PrescriptionService,
    ProductInput,
    ProductService,
)

FORMULA_ROWS = 4


def _number(value: str) -> Decimal | None:
    text = str(value or "").strip().replace(",", ".")
    if not text:
        return None
    try:
        number = Decimal(text)
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def _int(value: str) -> int | None:
    try:
        return int(str(value or "").strip())
    except ValueError:
        return None


def _errors(request: HttpRequest, error: InvalidInput) -> None:
    for problems in error.errors.values():
        for problem in problems:
            messages.error(request, problem)


def _all_categories(request: HttpRequest) -> list[tuple[str, str]]:
    """The supplement categories of the package's list and the organization's active ones (#89), by label."""
    from .service_api import NutritionService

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


def _formula(request: HttpRequest, ingredients: dict[str, Any]) -> tuple[tuple[str, Decimal, str], ...]:
    rows = []
    for index in range(FORMULA_ROWS):
        code = request.POST.get(f"ingredient_{index}", "")
        amount = _number(request.POST.get(f"amount_{index}", ""))
        if code and amount is not None and code in ingredients:
            rows.append((code, amount, ingredients[code].unit))
    return tuple(rows)


# ---------------------------------------------------------------------------------------------- catalog


@never_cache
@tenant_page()
def products(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    service = ProductService()
    try:
        ingredients = {item.code: item for item in service.ingredients(actor=request.user)}
    except NotFound:
        raise Http404 from None
    if request.method == "POST":
        data = ProductInput(
            name=request.POST.get("name", ""),
            kind=request.POST.get("kind", ""),
            category=request.POST.get("category", ""),
            ingredients=_formula(request, ingredients),
            unit_label=request.POST.get("unit_label", "") or "dose",
            default_route=request.POST.get("default_route", "") or "oral",
        )
        try:
            with transaction.atomic():
                service.create(actor=request.user, data=data, idempotency_key=uuid4().hex)
        except InvalidInput as error:
            _errors(request, error)
        except (NotFound, Forbidden):
            raise Http404 from None
        else:
            messages.success(request, gettext("Produto incluído no catálogo."))
            return redirect("med_nutrition:products", organization_id)
    return render(
        request,
        "med_nutrition/products.html",
        {
            "organization_id": organization_id,
            "products": service.products(actor=request.user, include_inactive=True),
            "ingredients": sorted(ingredients.values(), key=lambda item: item.name),
            "categories": _all_categories(request) + [("injectable", gettext("Injetável"))],
            "kinds": SupplementProduct.Kind.choices,
            "rows": range(FORMULA_ROWS),
        },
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
                expected_revision=_int(request.POST.get("revision", "")) or 0,
            )
    except (InvalidInput, Conflict):
        messages.error(request, gettext("O produto mudou enquanto você editava."))
    except (NotFound, Forbidden):
        raise Http404 from None
    return redirect("med_nutrition:products", organization_id)


# ---------------------------------------------------------------------------------------------- prescription


@never_cache
@tenant_page()
def prescription_new(request: HttpRequest, organization_id: UUID, chart_id: UUID) -> HttpResponse:
    service = PrescriptionService()
    if request.method == "POST":
        template = request.POST.get("template_id") or None
        phase = request.POST.get("training_phase") or None
        try:
            with transaction.atomic():
                info = service.draft(
                    actor=request.user,
                    chart_id=chart_id,
                    template_id=UUID(template) if template else None,
                    idempotency_key=uuid4().hex,
                    training_phase_id=UUID(phase) if phase else None,
                )
        except (NotFound, Forbidden, ValueError):
            raise Http404 from None
        if info.skipped:
            messages.warning(
                request,
                gettext("%(count)s item(ns) do modelo ficaram de fora: estão fora do que você pode prescrever.")
                % {"count": info.skipped},
            )
        return redirect("med_nutrition:prescription_edit", organization_id, info.header.sysid)
    from .service_api import PeriodizationService

    try:
        service.prescriptions(actor=request.user, chart_id=chart_id)
        periodizations = PeriodizationService().periodizations(actor=request.user, chart_id=chart_id)
    except NotFound:
        raise Http404 from None
    phases = [
        {"phase": phase, "periodization": item.title}
        for item in periodizations
        if item.is_active
        for phase in item.phases
    ]
    return render(
        request,
        "med_nutrition/prescription_new.html",
        {
            "organization_id": organization_id,
            "chart_id": chart_id,
            "templates": service.templates(actor=request.user),
            "protocols": dict(PrescriptionTemplate.Protocol.choices),
            "phases": phases,
            "chosen_phase": request.GET.get("phase", ""),
        },
    )


def _prescription(request: HttpRequest, prescription_id: UUID) -> Any:
    try:
        return PrescriptionService().prescription(actor=request.user, prescription_id=prescription_id)
    except NotFound:
        raise Http404 from None


@never_cache
@tenant_page()
def prescription_edit(request: HttpRequest, organization_id: UUID, prescription_id: UUID) -> HttpResponse:
    service = PrescriptionService()
    info = _prescription(request, prescription_id)
    if not info.writable:
        return redirect("med_nutrition:prescription", organization_id, prescription_id)
    ingredients = {item.code: item for item in ProductService().ingredients(actor=request.user) if item.allowed}
    if request.method == "POST":
        action = request.POST.get("action", "")
        revision = _int(request.POST.get("revision", "")) or 0
        posology = {
            "quantity": _number(request.POST.get("quantity", "")) or Decimal(1),
            "unit_label": request.POST.get("unit_label", ""),
            "times_per_day": _int(request.POST.get("times_per_day", "")) or 1,
            "duration_days": _int(request.POST.get("duration_days", "")),
            "route": request.POST.get("route", ""),
            "instructions": request.POST.get("instructions", ""),
        }
        try:
            with transaction.atomic():
                if action == "add_product":
                    product = request.POST.get("product_id", "")
                    service.add_item(
                        actor=request.user,
                        prescription_id=prescription_id,
                        data=PrescriptionItemInput(product_id=UUID(product), **posology),
                        expected_revision=revision,
                    )
                elif action == "add_formula":
                    service.add_item(
                        actor=request.user,
                        prescription_id=prescription_id,
                        data=PrescriptionItemInput(
                            category=request.POST.get("category", ""),
                            display_name=request.POST.get("display_name", ""),
                            formula=_formula(request, ingredients),
                            **posology,
                        ),
                        expected_revision=revision,
                    )
                elif action == "remove":
                    service.remove_item(
                        actor=request.user,
                        prescription_id=prescription_id,
                        item_id=UUID(request.POST.get("item_id", "")),
                        expected_revision=revision,
                    )
                elif action == "guidance":
                    service.set_guidance(
                        actor=request.user,
                        prescription_id=prescription_id,
                        patient_guidance=request.POST.get("patient_guidance", ""),
                        expected_revision=revision,
                    )
        except InvalidInput as error:
            _errors(request, error)
        except ValueError:
            messages.error(request, gettext("Escolha um produto do catálogo."))
        except Forbidden as error:
            if error.code != "council_scope":
                raise Http404 from None
            messages.error(request, str(error))
        except Conflict as error:
            messages.error(request, str(error) or gettext("A prescrição mudou enquanto você editava."))
        except NotFound:
            raise Http404 from None
        return redirect("med_nutrition:prescription_edit", organization_id, prescription_id)
    scope = NutritionService().my_scope(actor=request.user)
    return render(
        request,
        "med_nutrition/prescription_edit.html",
        {
            "organization_id": organization_id,
            "info": info,
            "products": [item for item in ProductService().products(actor=request.user) if item.allowed],
            "ingredients": sorted(ingredients.values(), key=lambda item: item.name),
            "categories": _categories(request, scope),
            "rows": range(FORMULA_ROWS),
            "scope": scope,
        },
    )


@never_cache
@tenant_page()
def prescription_view(request: HttpRequest, organization_id: UUID, prescription_id: UUID) -> HttpResponse:
    info = _prescription(request, prescription_id)
    context: dict[str, Any] = {
        "organization_id": organization_id,
        "info": info,
        "protocols": PrescriptionTemplate.Protocol.choices,
    }
    if request.GET.get("print") == "1":
        from applications.med_scheduling.service_api import SchedulingService

        try:
            context["practice"] = SchedulingService().practice(actor=request.user)
        except ServiceError:
            context["practice"] = None
        return render(request, "med_nutrition/prescription_print.html", context)
    return render(request, "med_nutrition/prescription.html", context)


@never_cache
@require_POST
@tenant_page()
def prescription_command(request: HttpRequest, organization_id: UUID, prescription_id: UUID) -> HttpResponse:
    service = PrescriptionService()
    action = request.POST.get("action", "")
    try:
        with transaction.atomic():
            if action == "issue":
                service.issue(
                    actor=request.user,
                    prescription_id=prescription_id,
                    acknowledge_alerts=request.POST.get("acknowledge") == "1",
                    expected_revision=_int(request.POST.get("revision", "")) or 0,
                )
                messages.success(request, gettext("Prescrição emitida no prontuário."))
            elif action == "copy":
                info = service.supersede(
                    actor=request.user, prescription_id=prescription_id, idempotency_key=uuid4().hex
                )
                if info.skipped:
                    messages.warning(
                        request,
                        gettext("%(count)s item(ns) ficaram de fora: estão fora do que você pode prescrever.")
                        % {"count": info.skipped},
                    )
                return redirect("med_nutrition:prescription_edit", organization_id, info.header.sysid)
            elif action == "template":
                service.create_template(
                    actor=request.user,
                    prescription_id=prescription_id,
                    name=request.POST.get("name", ""),
                    protocol=request.POST.get("protocol", "other"),
                    personal=request.POST.get("personal") == "1",
                    idempotency_key=uuid4().hex,
                )
                messages.success(request, gettext("Modelo salvo."))
            else:
                raise Http404
    except InvalidInput as error:
        _errors(request, error)
    except Forbidden as error:
        if error.code != "council_scope":
            raise Http404 from None
        messages.error(request, str(error))
    except Conflict as error:
        messages.error(request, str(error))
        return redirect(
            "med_nutrition:prescription_edit" if error.code != "issued" else "med_nutrition:prescription",
            organization_id,
            prescription_id,
        )
    except NotFound:
        raise Http404 from None
    return redirect("med_nutrition:prescription", organization_id, prescription_id)
