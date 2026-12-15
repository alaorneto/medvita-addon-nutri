"""``{% validation_badge kind code version %}``: whether the organization validated a formula or a reference data.

The badge comes from the core vocabulary (``med_nutrition.validation``, rendered by ``status_badge`` in
``tags/validation_badge.html``); the status is read once per request (``NutritionService.validation_status``).
Without a signed-in user (a document rendered off a request) the item shows as not validated: the safe
answer. ``version`` omitted means the newest registered version of the formula, as the forms offer it.
"""

from __future__ import annotations

from django import template

register = template.Library()


def _status(context, kind: str, code: str, version: object):
    if version is None and kind == "formula":
        from ..calc import registry

        try:
            version = registry.get(str(code)).version
        except KeyError:
            return None
    request = context.get("request")
    user = getattr(request, "user", None)
    if user is None or not getattr(user, "is_authenticated", False):
        return None
    from ..service_api import NutritionService

    return NutritionService().validation_status(actor=user).get(str(kind), str(code), version)


@register.inclusion_tag("med_nutrition/tags/validation_badge.html", takes_context=True)
def validation_badge(context, kind, code, version=None, detail=False):
    """The badge, and with ``detail`` who validated and when."""
    return {"info": _status(context, kind, code, version), "detail": detail}
