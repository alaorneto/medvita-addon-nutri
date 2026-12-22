"""How the nutrition pages write a value (#104): the energy with its thousands and where a food came from."""

from __future__ import annotations

from typing import Any

from django import template
from django.template.defaultfilters import floatformat
from django.utils.translation import gettext

register = template.Library()


@register.filter
def kcal(value: Any) -> str:
    """``1626`` as ``1.626 kcal``; nothing for no value."""
    return "" if value is None else gettext("%(value)s kcal") % {"value": floatformat(value, "0g")}


@register.filter
def food_source(item: Any) -> str:
    """The table and version of a food, or that the clinic registered it. ``item`` has the two source fields."""
    from applications.med_foods.service_api import CUSTOM_SOURCE

    if item.source_code == CUSTOM_SOURCE:
        return gettext("Alimento da clínica")
    return f"{item.source_code} {item.source_version}".strip()
