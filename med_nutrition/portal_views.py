"""The meal plan and the shopping list in the patient portal: only services marked ``allow_external``.

What the person may not read answers 404 whatever the reason (``PlanService.portal_plans``).
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from django.contrib import messages
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from applications.med_scheduling.service_api import SchedulingService
from skeleton.web.views import portal_page

from . import portal
from .service_api import PlanService


def _render(request: HttpRequest, template: str, context: dict[str, Any]) -> HttpResponse:
    """A page of the plan with how to reach the clinic at the foot, as every page the patient opens (medvita-core#462)."""
    clinics = SchedulingService().clinic_contacts(actor=request.user)
    return render(request, template, {**context, "clinics": clinics})


def _choose(
    request: HttpRequest, organization_id: UUID, plan_id: UUID | None, *, route: str, title: str, foods: bool = False
) -> tuple[UUID | None, HttpResponse | None]:
    """The plan of the page. Without one in the address: the only one there is, the list to choose from or the
    page that says there is none."""
    if plan_id is not None:
        return plan_id, None
    plans = [item for item in PlanService().portal_plans(actor=request.user) if item.has_foods or not foods]
    if len(plans) == 1:
        return plans[0].sysid, None
    context = {"organization_id": organization_id, "title": title, "plans": plans, "route": route, "foods": foods}
    return None, _render(request, "med_nutrition/portal_plans.html", context)


def _page(organization_id: UUID, header: Any, current: str) -> dict[str, Any]:
    """The frame of the two pages: the same title and, for a plan with foods, the two tabs."""
    tabs = [
        ("plan", "med_nutrition_portal:plan_of", gettext("Refeições")),
        ("shopping", "med_nutrition_portal:shopping_of", gettext("Lista de compras")),
    ]
    return {
        "organization_id": organization_id,
        "header": header,
        "tabs": [
            {"label": label, "url": reverse(route, args=(organization_id, header.sysid)), "current": code == current}
            for code, route, label in tabs
        ]
        if header.has_foods
        else [],
    }


@never_cache
@portal_page
@require_safe
def plan(request: HttpRequest, organization_id: UUID, plan_id: UUID | None = None) -> HttpResponse:
    """The plan in force of the person, or of who they answer for: the meals, the swaps and the guidance."""
    chosen, answer = _choose(
        request, organization_id, plan_id, route="med_nutrition_portal:plan_of", title=gettext("Meu plano alimentar")
    )
    if answer is not None:
        return answer
    info = PlanService().portal_plan(actor=request.user, plan_id=chosen)
    return _render(
        request, "med_nutrition/portal_plan.html", {**_page(organization_id, info.header, "plan"), "info": info}
    )


@never_cache
@portal_page
@require_safe
def plan_pdf(request: HttpRequest, organization_id: UUID, plan_id: UUID) -> HttpResponse:
    """The PDF of the plan, handed over by the chart, which records it in its trail."""
    url = PlanService().portal_plan_pdf_url(actor=request.user, plan_id=plan_id)
    if not url:
        messages.info(request, gettext("O PDF ainda está sendo preparado. Tente de novo em alguns minutos."))
        return redirect("med_nutrition_portal:plan_of", organization_id, plan_id)
    return HttpResponseRedirect(url)


@never_cache
@portal_page
@require_safe
def shopping(request: HttpRequest, organization_id: UUID, plan_id: UUID | None = None) -> HttpResponse:
    """What to buy for the plan. The marks stay in the device: nothing of them comes here."""
    chosen, answer = _choose(
        request,
        organization_id,
        plan_id,
        route="med_nutrition_portal:shopping_of",
        title=gettext("Lista de compras"),
        foods=True,
    )
    if answer is not None:
        return answer
    asked = request.GET.get("days", "")
    days = next((item for item in portal.DAYS if str(item) == asked), 7)
    info = PlanService().portal_shopping(actor=request.user, plan_id=chosen, days=days)
    page = _page(organization_id, info.header, "shopping")
    address = reverse("med_nutrition_portal:shopping_of", args=(organization_id, chosen))
    options = [
        {"label": gettext("%(days)s dias") % {"days": item}, "url": f"{address}?days={item}", "current": item == days}
        for item in portal.DAYS
    ]
    return _render(request, "med_nutrition/portal_shopping.html", {**page, "info": info, "day_options": options})
