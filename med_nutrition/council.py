"""What the actor may prescribe and order, by the council of the professional record (RN-07, RN-08, RN-09).

The council comes from the actor's active professional record in the schedule
(``SchedulingService.my_professional``), never from the access profile. A physician (CRM) may use
everything, injectables included: the medical act does not depend on the organization's list. A
nutritionist (CRN) may use only what the organization selected (plan, section 22.5). Anyone else,
without a record or with an inactive one, may use nothing (fail closed).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .models import ScopeKind

PHYSICIAN = "crm"
NUTRITIONIST = "crn"


@dataclass(frozen=True, slots=True)
class CouncilScope:
    """``allowed`` pairs each kind with the codes the actor may use (sorted); ``None`` means every code of the kind."""

    council: str
    council_label: str
    active: bool
    allowed: tuple[tuple[str, tuple[str, ...] | None], ...]
    injectables: bool

    def codes(self, kind: str) -> tuple[str, ...] | None:
        return dict(self.allowed).get(kind, ())

    def allows(self, kind: str, code: str) -> bool:
        codes = self.codes(kind)
        return codes is None or code in codes

    @property
    def empty(self) -> bool:
        return not self.injectables and all(codes == () for _kind, codes in self.allowed)


NOTHING = tuple((kind, ()) for kind in ScopeKind.values)
EVERYTHING = tuple((kind, None) for kind in ScopeKind.values)


def council_scope(*, actor: Any) -> CouncilScope:
    """The scope of the actor: everything for an active CRM, the organization's selection for an active CRN, nothing else."""
    from applications.med_scheduling.service_api import SchedulingService

    from .policies import workspace_queryset

    professional = SchedulingService().my_professional(actor=actor)
    if professional is None or not professional.is_active:
        return CouncilScope("", "", False, NOTHING, False)
    council = (professional.council or "").lower()
    label = professional.council_label
    if council == PHYSICIAN:
        return CouncilScope(council, label, True, EVERYTHING, True)
    if council != NUTRITIONIST:
        return CouncilScope(council, label, True, NOTHING, False)
    from .models import NutritionistScopeSelection

    rows = workspace_queryset(NutritionistScopeSelection, actor=actor, action="read").filter(enabled=True)
    chosen: dict[str, set[str]] = {kind: set() for kind in ScopeKind.values}
    for kind, code in rows.values_list("kind", "item_code"):
        chosen[kind].add(code)
    return CouncilScope(
        council, label, True, tuple((kind, tuple(sorted(codes))) for kind, codes in chosen.items()), False
    )


@dataclass(frozen=True, slots=True)
class CustomItem:
    """An item of ``ScopeCustomItem`` as the request keeps it (``request_memo`` holds frozen values only)."""

    pk: Any
    kind: str
    code: str
    label: str
    group: str
    reference: str
    category: str
    unit: str
    daily_min: Any
    daily_max: Any
    is_active: bool
    revision: int


def custom_items(*, actor: Any, include_inactive: bool = False) -> tuple[CustomItem, ...]:
    """The organization's own items of the list (``ScopeCustomItem``), once per request; nothing without reading."""
    from skeleton.service_api import request_memo

    from .models import ScopeCustomItem
    from .policies import workspace_queryset

    def load() -> tuple[CustomItem, ...]:
        rows = workspace_queryset(ScopeCustomItem, actor=actor, action="read").order_by("kind", "label", "code")
        return tuple(
            CustomItem(
                row.pk,
                row.kind,
                row.code,
                row.label,
                row.group,
                row.reference,
                row.category,
                row.unit,
                row.daily_min,
                row.daily_max,
                row.is_active,
                row.revision,
            )
            for row in rows
        )

    rows = request_memo("med_nutrition.custom_scope_items", getattr(actor, "pk", None), load)
    return rows if include_inactive else tuple(row for row in rows if row.is_active)


def ingredient_catalog(*, actor: Any) -> dict[str, Any]:
    """The package's ingredients and the organization's active ingredients and phytotherapics (#89).

    The organization's have no UL (``None`` in every band) and may have a daily range.
    """
    from .calc.supplements import BANDS, Ingredient, ingredients
    from .models import ScopeKind

    catalog = dict(ingredients())
    for row in custom_items(actor=actor):
        if row.kind in (ScopeKind.INGREDIENT, ScopeKind.PHYTOTHERAPIC):
            catalog[row.code] = Ingredient(
                row.code, row.label, row.category, row.unit, (None,) * len(BANDS), "", row.daily_min, row.daily_max
            )
    return catalog


def custom_categories(*, actor: Any) -> tuple[tuple[str, str], ...]:
    """``(code, label)`` of the organization's active supplement categories."""
    from .models import ScopeKind

    return tuple(
        (row.code, row.label) for row in custom_items(actor=actor) if row.kind == ScopeKind.SUPPLEMENT_CATEGORY
    )


def item_allowed(scope: CouncilScope, *, category: str, kind: str, ingredients: tuple[str, ...]) -> bool:
    """Whether a prescription item is inside the actor's scope: its category, its product type and every ingredient.

    ``injectable`` is a category only a physician uses (RN-07); everything else follows the scope (RN-08).
    """
    if not scope.active:
        return False
    if category == "injectable":
        if not scope.injectables:
            return False
    elif not scope.allows("supplement_category", category):
        return False
    if kind and not scope.allows("product_type", kind):
        return False
    # An ingredient of a formula may be a phytotherapic of the organization's list (#89).
    return all(scope.allows("ingredient", code) or scope.allows("phytotherapic", code) for code in ingredients)


def lab_scope(*, actor: Any) -> Any:
    """The rule of the lab orders of the Core (``register_lab_scope``): everything for an active CRM, the markers
    and panels selected by the organization for an active CRN, nothing for anyone else."""
    from applications.med_records.service_api import LabScope

    scope = council_scope(actor=actor)
    if not scope.active:
        return LabScope(frozenset(), frozenset())
    markers = scope.codes("lab_marker")
    panels = scope.codes("lab_panel")
    return LabScope(
        None if markers is None else frozenset(markers),
        None if panels is None else frozenset(panels),
    )
