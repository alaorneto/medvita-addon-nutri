"""Pure calculation of the food app: sums of nutrients of a list of items and label conversion.

No ORM, no Django, no clock, no network: values in, frozen results out (AGENTS.md, "Motor de
cálculo"). Every number is a ``Decimal`` computed in a fixed context and rounded only on output.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Context, Decimal, localcontext
from uuid import UUID

from .nutrients import BY_CODE, CODES, NUTRIENTS, Nutrient

CONTEXT = Context(prec=28, rounding=ROUND_HALF_EVEN)
HUNDRED = Decimal(100)
_REF = re.compile(r"^(g|c|r):([0-9a-fA-F-]{36})$")


class ComputeError(ValueError):
    """An input the calculation refuses (non-positive grams, malformed reference)."""


@dataclass(frozen=True, slots=True)
class FoodRef:
    """An opaque reference to a food: ``g:<sysid>`` (global table), ``c:<sysid>`` (clinic's own food) or
    ``r:<sysid>`` (clinic's recipe, #91)."""

    kind: str
    sysid: UUID

    @property
    def is_global(self) -> bool:
        return self.kind == "g"

    @property
    def is_recipe(self) -> bool:
        return self.kind == "r"

    def __str__(self) -> str:
        return f"{self.kind}:{self.sysid}"


def parse_ref(value: object) -> FoodRef:
    """A ``FoodRef`` from its text; ``ComputeError`` for anything else."""
    if isinstance(value, FoodRef):
        return value
    match = _REF.match(value) if isinstance(value, str) else None
    if match is None:
        raise ComputeError("malformed food reference")
    try:
        return FoodRef(match.group(1), UUID(match.group(2)))
    except ValueError:
        raise ComputeError("malformed food reference") from None


def fold(value: str) -> str:
    """Lower case without accents and with single spaces: the searchable form of a name."""
    decomposed = unicodedata.normalize("NFKD", str(value or ""))
    return " ".join("".join(char for char in decomposed if not unicodedata.combining(char)).lower().split())


@dataclass(frozen=True, slots=True)
class ItemInput:
    """One item of a list: how many grams and the nutrients per 100 g of that food (missing = unknown)."""

    grams: Decimal
    nutrients: Mapping[str, Decimal]


@dataclass(frozen=True, slots=True)
class NutrientTotals:
    """Totals per nutrient, unrounded; ``incomplete`` names the nutrients some item did not have.

    A nutrient no item has is absent from ``values`` (unknown) and is in ``incomplete`` when the
    list is not empty.
    """

    values: tuple[tuple[str, Decimal], ...]
    incomplete: frozenset[str]

    def get(self, code: str) -> Decimal | None:
        return dict(self.values).get(code)

    def rounded(self, code: str) -> Decimal | None:
        """The total rounded to the output decimals of the nutrient (half even)."""
        value = self.get(code)
        if value is None:
            return None
        return round_output(code, value)


def nutrients() -> tuple[Nutrient, ...]:
    """The registry of nutrients (code, unit, label, output decimals), in the order screens show them."""
    return NUTRIENTS


def round_output(code: str, value: Decimal) -> Decimal:
    decimals = BY_CODE[code].decimals
    with localcontext(CONTEXT):
        return value.quantize(Decimal(1).scaleb(-decimals))


def item_nutrients(item: ItemInput) -> dict[str, Decimal]:
    """The nutrients of one item: ``per_100g × grams ÷ 100``, for the nutrients the food has."""
    with localcontext(CONTEXT):
        grams = Decimal(item.grams)
        if grams <= 0:
            raise ComputeError("grams must be positive")
        return {code: Decimal(value) * grams / HUNDRED for code, value in item.nutrients.items() if code in BY_CODE}


def sum_items(items: Iterable[ItemInput]) -> NutrientTotals:
    """Sum the nutrients of the items; a nutrient missing in any item marks the total incomplete."""
    items = tuple(items)
    totals: dict[str, Decimal] = {}
    present: dict[str, int] = {}
    with localcontext(CONTEXT):
        for item in items:
            for code, value in item_nutrients(item).items():
                totals[code] = totals.get(code, Decimal(0)) + value
                present[code] = present.get(code, 0) + 1
    incomplete = frozenset(code for code in CODES if items and present.get(code, 0) < len(items))
    ordered = tuple((code, totals[code]) for code in CODES if code in totals)
    return NutrientTotals(ordered, incomplete)


def per_100g(values: Mapping[str, Decimal], serving_grams: Decimal) -> dict[str, Decimal]:
    """Convert a nutrition label given per serving into values per 100 g (``value × 100 ÷ serving``)."""
    with localcontext(CONTEXT):
        serving = Decimal(serving_grams)
        if serving <= 0:
            raise ComputeError("serving must be positive")
        return {code: Decimal(value) * HUNDRED / serving for code, value in values.items()}


def grams_for_energy(target_kcal: Decimal, energy_per_100g: Decimal) -> Decimal:
    """The grams of a food that give ``target_kcal`` (substitution by energy); unrounded."""
    with localcontext(CONTEXT):
        energy = Decimal(energy_per_100g)
        if energy <= 0:
            raise ComputeError("food without energy")
        return Decimal(target_kcal) * HUNDRED / energy


@dataclass(frozen=True, slots=True)
class RecipeTotals:
    """The nutrients of a recipe (RF-21): of the whole recipe, of one serving and per 100 g of it as served.

    ``grams`` is the sum of the ingredients; ``yield_grams`` the weight after preparation (the sum when
    not given). ``incomplete`` names the nutrients some ingredient did not have: their sums are
    partial, so ``vector`` (what a plan photographs, per 100 g) leaves them out, as unknown.
    """

    total: NutrientTotals
    per_serving: tuple[tuple[str, Decimal], ...]
    per_100g: tuple[tuple[str, Decimal], ...]
    grams: Decimal
    yield_grams: Decimal
    serving_grams: Decimal
    incomplete: frozenset[str]

    @property
    def vector(self) -> tuple[tuple[str, Decimal], ...]:
        return tuple((code, value) for code, value in self.per_100g if code not in self.incomplete)


def recipe_totals(items: Iterable[ItemInput], *, servings: int, yield_grams: Decimal | None = None) -> RecipeTotals:
    """Total, per serving and per 100 g of a recipe of ``servings`` servings; unrounded."""
    items = tuple(items)
    if not items:
        raise ComputeError("a recipe needs an ingredient")
    if type(servings) is not int or servings < 1:
        raise ComputeError("servings must be a positive integer")
    total = sum_items(items)
    with localcontext(CONTEXT):
        grams = sum((Decimal(item.grams) for item in items), Decimal(0))
        weight = grams if yield_grams is None else Decimal(yield_grams)
        if weight <= 0:
            raise ComputeError("yield must be positive")
        count = Decimal(servings)
        per_serving = tuple((code, value / count) for code, value in total.values)
        per_hundred = tuple((code, value * HUNDRED / weight) for code, value in total.values)
        return RecipeTotals(total, per_serving, per_hundred, grams, weight, weight / count, total.incomplete)
