"""The meal plan in the patient portal (medvita-business#227): what the external person reads, and of whom.

The patients are the ones the portal's app links to the person with the scope ``documents``
(``PatientService.portal_patients``), the check the portal makes for the clinical documents. Of them, only
the finalized plan in force, delivered through the portal. What is not one of these is as if it did not
exist: every page and method asks here again on each request, so a link revoked, a scope removed, a plan
replaced or archived closes the page.

The person never reaches the food library or the agenda: what the sheet needs from them (who wrote the
plan, the recipes opened, the names of the groups) is written in the plan when it is delivered
(``delivery_content``). No module but ``service_api.py`` calls this one.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from .calc.shopping import ShoppingItem, ShoppingRecipe

PORTAL_SCOPE = "documents"
# The purpose this app registers: the plan and the guidance by the app or the portal (``integration.py``).
PURPOSE = "med_nutrition.patient_app"
DAYS = (3, 7, 14)


def portal_patients(actor: Any) -> dict[UUID, Any]:
    """The patients whose plan the person may read, by ``sysid``: never one with the processing restricted."""
    from applications.med_patients.service_api import PatientService

    return {
        item.sysid: item
        for item in PatientService().portal_patients(actor=actor, scope=PORTAL_SCOPE)
        if not item.processing_restricted and not item.anonymized
    }


def _withdrew(actor: Any, patient_id: UUID) -> bool:
    """The patient took back the consent of this app's purpose. The registry answers only who acts for the
    patient; for a companion the scope ``documents``, which the patient gives and takes back, is what counts."""
    from applications.med_patients.service_api import PatientService
    from skeleton.service_api import NotFound

    try:
        consents = PatientService().consents_in_portal(actor=actor, patient_id=patient_id)
    except NotFound:
        return False
    found = [item.status for item in consents if item.purpose == PURPOSE]
    return bool(found) and "granted" not in found


def plans_in_force(actor: Any) -> list[tuple[Any, str]]:
    """``(plan, patient's name)`` of each plan the person reads, by that name; one for each chart at most. The
    name is empty for who reads the plans of only one patient: the page then has no one to tell apart."""
    from . import common
    from .models import MealPlan
    from .service_api import _plan_header
    from .situation import plan_states

    patients = portal_patients(actor)
    if not patients:
        return []
    by_chart: dict[UUID, list[Any]] = {}
    # The portal reaches no member record by access: the app's link above is the authorization.
    for row in MealPlan.objects.filter(patient_id__in=tuple(patients), sealed_at__isnull=False).order_by(
        "-created_at", "sysid"
    ):
        by_chart.setdefault(row.chart_id, []).append(row)
    if not by_chart:
        return []
    today = common.today(actor)
    found = []
    for rows in by_chart.values():
        states = plan_states([_plan_header(row) for row in rows], today)
        found += [row for row in rows if states[row.pk] == "current" and row.delivered_via == MealPlan.Delivery.PORTAL]
    withdrew = {pk for pk in {row.patient_id for row in found} if _withdrew(actor, pk)}
    readable = [
        (row, patients[row.patient_id].display_name if len(patients) > 1 else "")
        for row in found
        if row.patient_id not in withdrew
    ]
    return sorted(readable, key=lambda pair: (pair[1].casefold(), pair[0].code))


def write_content(*, author: str, recipes: dict[str, ShoppingRecipe], groups: dict[str, str]) -> dict[str, Any]:
    """``MealPlan.delivery_content``: the answers of the other apps the person of the portal cannot ask for."""
    return {
        "author": author,
        "groups": [[code, name] for code, name in groups.items()],
        "recipes": {
            ref: {
                "yield": str(recipe.yield_grams),
                "items": [[item.ref, item.name, item.group_code, str(item.grams)] for item in recipe.ingredients],
            }
            for ref, recipe in recipes.items()
        },
    }


def read_content(content: Any) -> tuple[str, dict[str, ShoppingRecipe], dict[str, str]]:
    """``(author, recipes, groups)`` of a delivered plan; a plan delivered without them has none, and its
    recipes stay as one line of the shopping list."""
    if not isinstance(content, dict) or not content:
        return "", {}, {}
    try:
        recipes = {
            ref: ShoppingRecipe(
                Decimal(recipe["yield"]),
                tuple(ShoppingItem(item, name, group, Decimal(grams)) for item, name, group, grams in recipe["items"]),
            )
            for ref, recipe in content["recipes"].items()
        }
        return content["author"], recipes, {code: name for code, name in content["groups"]}
    except (KeyError, TypeError, ValueError, InvalidOperation):
        return "", {}, {}
