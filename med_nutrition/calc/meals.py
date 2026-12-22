"""Totals and alerts of a meal plan, from an in-memory snapshot of the plan (RF-16, RF-23, RNF-12).

The snapshot is what the service read once from the photographed items: nothing here reads the
database or the food table. Totals are per meal and per day, unrounded; the percentages of the
targets and the energy share of the macronutrients are rounded only here, for output (1 decimal).

Alerts match the folded food names against the terms of each allergen group
(``refdata/allergen_synonyms_v1.csv``): an active allergy of the chart (by its substance) or a
restriction of the nutrition profile (``lactose`` → milk, ``gluten`` → gluten) or an intolerance
written there (free text: each term by its group, or by its own words when no group has it). An allergy that is
severe or of unknown severity is *serious*: finalizing the plan with it needs the author's
acknowledgement. Alerts never carry the patient's name.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal, localcontext
from functools import lru_cache
from pathlib import Path

from .registry import CONTEXT

SYNONYMS_FILE = Path(__file__).resolve().parents[1] / "refdata" / "allergen_synonyms_v1.csv"
HUNDRED = Decimal(100)
ONE_DECIMAL = Decimal("0.1")
# kcal per gram of each macronutrient (Atwater general factors).
ATWATER = (("protein_g", Decimal(4)), ("carbohydrate_g", Decimal(4)), ("lipid_g", Decimal(9)))
TARGETS = ("energy_kcal", "protein_g", "carbohydrate_g", "lipid_g")
RESTRICTION_GROUPS = {"lactose": "milk", "gluten": "gluten"}
# What separates two intolerances in the free text of the profile.
SEPARATORS = re.compile(r"[,;.\n/]+|\s+e\s+", re.IGNORECASE)
SERIOUS_SEVERITIES = frozenset({"severe", "unknown"})


@dataclass(frozen=True, slots=True)
class ItemSnapshot:
    key: str
    food_name: str
    grams: Decimal
    nutrients: tuple[tuple[str, Decimal], ...]
    group_code: str = ""


@dataclass(frozen=True, slots=True)
class MealSnapshot:
    key: str
    label: str
    items: tuple[ItemSnapshot, ...]


@dataclass(frozen=True, slots=True)
class PlanSnapshot:
    meals: tuple[MealSnapshot, ...]


@dataclass(frozen=True, slots=True)
class MealTotals:
    key: str
    label: str
    values: tuple[tuple[str, Decimal], ...]
    incomplete: frozenset[str]


@dataclass(frozen=True, slots=True)
class PlanTotals:
    meals: tuple[MealTotals, ...]
    day: tuple[tuple[str, Decimal], ...]
    incomplete: frozenset[str]
    # Percentage of each target given (energy and macronutrients), rounded to 1 decimal.
    target_percent: tuple[tuple[str, Decimal], ...]
    # Share of the day's energy from protein, carbohydrate and lipid (Atwater), rounded to 1 decimal.
    energy_share: tuple[tuple[str, Decimal], ...]


def _sum(items: Iterable[ItemSnapshot]) -> tuple[dict[str, Decimal], frozenset[str]]:
    items = tuple(items)
    totals: dict[str, Decimal] = {}
    present: dict[str, int] = {}
    with localcontext(CONTEXT):
        for item in items:
            grams = Decimal(item.grams)
            for code, value in item.nutrients:
                totals[code] = totals.get(code, Decimal(0)) + Decimal(value) * grams / HUNDRED
                present[code] = present.get(code, 0) + 1
    incomplete = frozenset(code for code, count in present.items() if count < len(items))
    return totals, incomplete


def plan_totals(snapshot: PlanSnapshot, targets: Mapping[str, Decimal] | None = None) -> PlanTotals:
    """Totals per meal and per day, the percentage of each target and the energy share of the macronutrients."""
    meals = []
    for meal in snapshot.meals:
        values, incomplete = _sum(meal.items)
        meals.append(MealTotals(meal.key, meal.label, tuple(sorted(values.items())), incomplete))
    day, incomplete = _sum(item for meal in snapshot.meals for item in meal.items)
    percent = []
    share = []
    with localcontext(CONTEXT):
        for code in TARGETS:
            goal = (targets or {}).get(code)
            if goal and code in day:
                percent.append((code, (day[code] * HUNDRED / Decimal(goal)).quantize(ONE_DECIMAL)))
        energy = sum((day.get(code, Decimal(0)) * factor for code, factor in ATWATER), Decimal(0))
        if energy > 0:
            for code, factor in ATWATER:
                if code in day:
                    share.append((code, (day[code] * factor * HUNDRED / energy).quantize(ONE_DECIMAL)))
    return PlanTotals(tuple(meals), tuple(sorted(day.items())), incomplete, tuple(percent), tuple(share))


# ---------------------------------------------------------------------------------------------- alerts


def fold(value: str) -> str:
    """Lower case without accents, punctuation as spaces, single spaces: the form the terms are compared in."""
    decomposed = unicodedata.normalize("NFKD", str(value or ""))
    plain = "".join(char for char in decomposed if not unicodedata.combining(char)).lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", plain).split())


@dataclass(frozen=True, slots=True)
class AllergenGroup:
    code: str
    label: str
    terms: tuple[str, ...]


@lru_cache(maxsize=1)
def allergen_groups() -> tuple[AllergenGroup, ...]:
    rows: dict[str, tuple[str, list[str]]] = {}
    for line in SYNONYMS_FILE.read_text(encoding="utf-8").splitlines()[1:]:
        if not line:
            continue
        code, label, term = line.split(";")
        rows.setdefault(code, (label, []))[1].append(fold(term))
    return tuple(AllergenGroup(code, label, tuple(terms)) for code, (label, terms) in rows.items())


def _contains(text: str, term: str) -> bool:
    return f" {term} " in f" {text} "


def groups_of(substance: str) -> tuple[str, ...]:
    """The allergen groups an allergy substance names (by the group label or any of its terms)."""
    text = fold(substance)
    return tuple(
        group.code
        for group in allergen_groups()
        if _contains(text, fold(group.label)) or any(_contains(text, term) for term in group.terms)
    )


@dataclass(frozen=True, slots=True)
class Alert:
    code: str
    kind: str  # "allergy", "intolerance" or "restriction"
    group: str
    item_key: str
    meal_label: str
    food_name: str
    cause: str  # the allergy substance, the intolerance as written or the restriction code
    serious: bool


@dataclass(frozen=True, slots=True)
class Cause:
    """Why a food alerts: the terms its name is searched for."""

    kind: str
    group: str
    text: str
    serious: bool
    terms: tuple[str, ...]

    def matches(self, food_name: str) -> bool:
        name = fold(food_name)
        return any(_contains(name, term) for term in self.terms)


def causes_of(
    *,
    restrictions: Iterable[str] = (),
    allergies: Iterable[tuple[str, str]] = (),
    intolerances: str = "",
) -> tuple[Cause, ...]:
    """What to look for in the foods of a patient; an intolerance already known as an allergy or a restriction
    of the same group says nothing new."""
    terms = {group.code: group.terms for group in allergen_groups()}
    causes = []
    for substance, severity in allergies:
        for group in groups_of(substance):
            causes.append(Cause("allergy", group, substance, severity in SERIOUS_SEVERITIES, terms[group]))
    for restriction in restrictions:
        group = RESTRICTION_GROUPS.get(restriction)
        if group:
            causes.append(Cause("restriction", group, restriction, False, terms.get(group, ())))
    known = {cause.group for cause in causes}
    for written in SEPARATORS.split(intolerances or ""):
        text = " ".join(written.split())
        plain = fold(text)
        if len(plain) < 3:
            continue
        groups = groups_of(text)
        for group in groups:
            if group not in known:
                known.add(group)
                causes.append(Cause("intolerance", group, text, False, terms[group]))
        if not groups:
            causes.append(Cause("intolerance", "", text, False, (plain,)))
    return tuple(causes)


def alerts(
    snapshot: PlanSnapshot,
    *,
    restrictions: Iterable[str] = (),
    allergies: Iterable[tuple[str, str]] = (),
    intolerances: str = "",
) -> tuple[Alert, ...]:
    """Alerts of the plan: ``allergies`` are ``(substance, severity)`` of the active allergies of the chart and
    ``intolerances`` the text of the profile."""
    causes = causes_of(restrictions=restrictions, allergies=allergies, intolerances=intolerances)
    found: dict[str, Alert] = {}
    for meal in snapshot.meals:
        for item in meal.items:
            for cause in causes:
                if not cause.matches(item.food_name):
                    continue
                code = f"{cause.kind}:{cause.group or cause.terms[0]}:{item.key}"
                current = found.get(code)
                if current is None or (cause.serious and not current.serious):
                    found[code] = Alert(
                        code, cause.kind, cause.group, item.key, meal.label, item.food_name, cause.text, cause.serious
                    )
    return tuple(sorted(found.values(), key=lambda alert: (not alert.serious, alert.meal_label, alert.code)))
