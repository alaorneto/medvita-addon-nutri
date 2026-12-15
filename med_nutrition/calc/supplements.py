"""Ingredients of supplements and formulas, their daily amount and the upper limits (RF-25, RF-27).

``refdata/supplement_ingredients_v1.csv`` lists the ingredients a product or a compounded formula
may use (the same codes as the ``ingredient`` items of the scope catalog), with the unit and the UL
by age band for supplements. A daily amount above the UL is an alert that does not block: issuing
needs the author's acknowledgement. The values come from secondary literature (``CHECKED``); the
organization validates them (``validation.py``). An ingredient the organization registered (#89) has
no UL but may have a daily range: a daily amount below or above it is an alert of the same kind.
The functions take the catalog (the package's, merged with the organization's by ``council.py``).
Pure module.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal, localcontext
from functools import lru_cache
from pathlib import Path

from .registry import CONTEXT

INGREDIENTS_FILE = Path(__file__).resolve().parents[1] / "refdata" / "supplement_ingredients_v1.csv"
CHECKED = False
UNITS = ("g", "mg", "mcg", "ufc")
# Age bands of the UL columns, in months: [from, to).
BANDS = ((12, 48), (48, 108), (108, 168), (168, 228), (228, 10**6))
INJECTABLE = "injectable"


@dataclass(frozen=True, slots=True)
class Ingredient:
    code: str
    name: str
    category: str
    unit: str
    uls: tuple[Decimal | None, ...]
    ul_note: str
    daily_min: Decimal | None = None
    daily_max: Decimal | None = None

    def ul(self, age_months: int) -> Decimal | None:
        """The UL for the age; ``None`` below one year (no UL for infants here) or without a UL."""
        for (low, high), value in zip(BANDS, self.uls, strict=True):
            if low <= age_months < high:
                return value
        return None


@lru_cache(maxsize=1)
def ingredients() -> dict[str, Ingredient]:
    found = {}
    for line in INGREDIENTS_FILE.read_text(encoding="utf-8").splitlines()[1:]:
        if not line:
            continue
        code, name, category, unit, *uls, note = line.split(";")
        found[code] = Ingredient(
            code, name, category, unit, tuple(Decimal(value) if value else None for value in uls), note
        )
    return found


class IngredientError(ValueError):
    def __init__(self, code: str, reason: str) -> None:
        super().__init__(f"{code}: {reason}")
        self.code = code
        self.reason = reason


def check_ingredients(
    values: Iterable[tuple[str, Decimal, str]], catalog: Mapping[str, Ingredient] | None = None
) -> tuple[tuple[str, Decimal, str], ...]:
    """``(code, amount, unit)`` of a product or formula: a known ingredient, its own unit, a positive amount, no repeats."""
    catalog = ingredients() if catalog is None else catalog
    seen = set()
    clean = []
    for code, amount, unit in values:
        found = catalog.get(code)
        if found is None:
            raise IngredientError(str(code), "unknown")
        if code in seen:
            raise IngredientError(code, "repeated")
        if unit != found.unit:
            raise IngredientError(code, "unit")
        try:
            number = Decimal(str(amount))
        except ArithmeticError:
            raise IngredientError(code, "amount") from None
        if not number.is_finite() or number <= 0 or number > Decimal("1e12"):
            raise IngredientError(code, "amount")
        seen.add(code)
        clean.append((code, number, unit))
    if not clean:
        raise IngredientError("", "empty")
    return tuple(clean)


@dataclass(frozen=True, slots=True)
class DoseAlert:
    key: str
    ingredient: str
    name: str
    daily: Decimal
    ul: Decimal
    unit: str
    # ``ul``: above the UL of the age; ``above_range``/``below_range``: out of the organization's daily
    # range, and then ``ul`` holds the bound that was crossed.
    kind: str = "ul"


def daily_amount(amount: Decimal, quantity: Decimal, times_per_day: int) -> Decimal:
    """The ingredient per day: its amount per unit × the units per take × the takes per day."""
    with localcontext(CONTEXT):
        return Decimal(amount) * Decimal(quantity) * times_per_day


def dose_alerts(
    items: Iterable[tuple[str, Iterable[tuple[str, Decimal, str]], Decimal, int]],
    *,
    age_months: int,
    catalog: Mapping[str, Ingredient] | None = None,
) -> tuple[DoseAlert, ...]:
    """Ingredients whose daily total, summed over the items, passes the UL of the age or leaves the daily range.

    ``items`` are ``(key, ingredients, quantity, times_per_day)``; the alert names the first item of the
    ingredient. Several items of the same ingredient add up.
    """
    catalog = ingredients() if catalog is None else catalog
    totals: dict[str, Decimal] = {}
    first: dict[str, str] = {}
    with localcontext(CONTEXT):
        for key, rows, quantity, times in items:
            for code, amount, _unit in rows:
                totals[code] = totals.get(code, Decimal(0)) + daily_amount(amount, quantity, times)
                first.setdefault(code, key)
    alerts = []
    for code, total in totals.items():
        found = catalog.get(code)
        ul = found.ul(age_months) if found else None
        if ul is not None and total > ul:
            alerts.append(DoseAlert(first[code], code, found.name, total, ul, found.unit))
        if found is None:
            continue
        if found.daily_max is not None and total > found.daily_max:
            alerts.append(DoseAlert(first[code], code, found.name, total, found.daily_max, found.unit, "above_range"))
        if found.daily_min is not None and total < found.daily_min:
            alerts.append(DoseAlert(first[code], code, found.name, total, found.daily_min, found.unit, "below_range"))
    return tuple(sorted(alerts, key=lambda alert: (alert.ingredient, alert.kind)))
