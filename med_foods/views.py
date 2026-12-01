"""Pages of the food app: they call only ``service_api`` (never a model)."""

from __future__ import annotations

from django.http import Http404
from django.template.response import TemplateResponse

from skeleton.service_api import NotFound
from skeleton.web.views import tenant_page

from .service_api import FoodService


@tenant_page()
def home(request, organization_id):
    try:
        library = FoodService().library(actor=request.user)
    except NotFound:
        raise Http404 from None
    return TemplateResponse(request, "med_foods/home.html", {"library": library})
