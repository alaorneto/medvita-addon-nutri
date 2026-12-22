"""Pages of the meal plan templates (#38, #105): what each one brings, its name and tags, and taking it out of use."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from django import forms
from django.contrib import messages
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext, ngettext
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache

from applications.med_foods.service_api import FoodService
from skeleton.service_api import Conflict, Forbidden, InvalidInput, NotFound
from skeleton.web.views import tenant_page

from .plan_forms import apply_errors, split_tags
from .service_api import TemplateService


def library_tabs(request: HttpRequest, organization_id: UUID, current: str) -> list[dict[str, Any]]:
    """The one row of tabs of the nutrition area, from the registry of ``med_foods``."""
    return [
        {
            "url": reverse(tab.url_name, args=(organization_id,)),
            "label": tab.label,
            "icon": tab.icon,
            "current": tab.code == current,
        }
        for tab in FoodService().library_tabs(actor=request.user)
    ]


@never_cache
@tenant_page()
def templates_list(request: HttpRequest, organization_id: UUID) -> HttpResponse:
    return render(
        request,
        "med_nutrition/templates.html",
        {
            "organization_id": organization_id,
            "tabs": library_tabs(request, organization_id, "med_nutrition.templates"),
            "templates": TemplateService().details(actor=request.user, include_inactive=True),
        },
    )


class TemplateForm(forms.Form):
    name = forms.CharField(label=_("Nome"), max_length=120)
    tags = forms.CharField(label=_("Etiquetas"), required=False, max_length=400, help_text=_("Separadas por vírgula."))
    is_active = forms.BooleanField(
        label=_("Em uso"), required=False, help_text=_("Fora de uso, ele não aparece ao montar um plano.")
    )
    sections = (("", (("name", 12), ("tags", 12), ("is_active", 12))),)


@never_cache
@tenant_page()
def template_edit(request: HttpRequest, organization_id: UUID, template_id: UUID) -> HttpResponse:
    try:
        detail = TemplateService().template(actor=request.user, template_id=template_id)
    except NotFound:
        raise Http404 from None
    found = detail.info
    form = TemplateForm(
        request.POST or None, initial={"name": found.name, "tags": ", ".join(found.tags), "is_active": found.is_active}
    )
    revision = request.POST.get("revision", "")
    if request.method == "POST" and form.is_valid():
        values = form.cleaned_data
        try:
            with transaction.atomic():
                TemplateService().update(
                    actor=request.user,
                    template_id=template_id,
                    name=values["name"],
                    tags=split_tags(values["tags"]),
                    is_active=values["is_active"],
                    expected_revision=int(revision) if revision.isdigit() else 0,
                )
        except InvalidInput as error:
            apply_errors(form, error.errors)
        except Conflict:
            form.add_error(None, gettext("O modelo mudou enquanto você editava. Abra de novo e repita."))
        except (NotFound, Forbidden):
            raise Http404 from None
        else:
            messages.success(request, gettext("Modelo salvo."))
            return redirect("med_nutrition:templates", organization_id)
    foods = sum(len(meal.foods) for meal in detail.meals)
    return render(
        request,
        "med_nutrition/template_edit.html",
        {
            "organization_id": organization_id,
            "template": found,
            "detail": detail,
            "form": form,
            "page_title": found.name,
            "breadcrumbs": [
                {
                    "label": gettext("Modelos de plano"),
                    "url": reverse("med_nutrition:templates", args=(organization_id,)),
                },
                {"label": found.name},
            ],
            "description": " · ".join(
                (
                    gettext("Modelo pessoal") if found.personal else gettext("Modelo da clínica"),
                    ngettext("%(count)s refeição", "%(count)s refeições", len(detail.meals))
                    % {"count": len(detail.meals)},
                    ngettext("%(count)s alimento", "%(count)s alimentos", foods) % {"count": foods},
                )
            ),
        },
        status=400 if request.method == "POST" else 200,
    )
