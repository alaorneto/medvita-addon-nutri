"""The shopping list of a meal plan (RF-22, #92), from the photographed items: pure.

The plan is a day: the list multiplies each food by the number of days. A recipe is opened into
its ingredients, in the proportion of the portion the plan uses (item grams ÷ recipe yield). The
same food in several meals or recipes becomes one line. A line keeps the household measure of the
plan when every use of the food has the same measure; the count is rounded up to the half measure,
and the grams up to the whole gram: a list never asks to buy less than the plan uses. Lines are
grouped by the food's group, in the order given, the foods without a group last.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal, localcontext

from .registry import CONTEXT

MAX_DAYS = 31
HALF = Decimal("0.5")
ONE = Decimal(1)


class ShoppingError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class ShoppingItem:
    """A food of the plan (or an ingredient of a recipe), in grams per day of the plan."""

    ref: str
    name: str
    group_code: str
    grams: Decimal
    measure_label: str = ""
    measure_grams: Decimal | None = None


@dataclass(frozen=True, slots=True)
class ShoppingRecipe:
    """A recipe as it is now: its ready weight and its ingredients, in grams of the whole recipe."""

    yield_grams: Decimal
    ingredients: tuple[ShoppingItem, ...]


@dataclass(frozen=True, slots=True)
class ShoppingLine:
    ref: str
    name: str
    grams: Decimal
    measure_label: str
    measure_count: Decimal | None
    from_recipe: bool


@dataclass(frozen=True, slots=True)
class ShoppingGroup:
    group_code: str
    lines: tuple[ShoppingLine, ...]


@dataclass(frozen=True, slots=True)
class ShoppingList:
    days: int
    groups: tuple[ShoppingGroup, ...]
    missing_recipes: tuple[str, ...]


def _up(value: Decimal, step: Decimal) -> Decimal:
    return (value / step).to_integral_value(rounding=ROUND_CEILING) * step


def shopping_list(
    items: Iterable[ShoppingItem],
    *,
    days: int,
    recipes: Mapping[str, ShoppingRecipe],
    group_order: Sequence[str] = (),
) -> ShoppingList:
    """The aggregated list for ``days`` days. A recipe reference not in ``recipes`` stays one line, by name,
    and is reported in ``missing_recipes``."""
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= MAX_DAYS:
        raise ShoppingError("days")
    with localcontext(CONTEXT):
        totals: dict[str, dict] = {}
        missing: list[str] = []

        def add(item: ShoppingItem, grams: Decimal, from_recipe: bool) -> None:
            line = totals.setdefault(
                item.ref,
                {
                    "name": item.name,
                    "group": item.group_code,
                    "grams": Decimal(0),
                    "measures": set(),
                    "from_recipe": False,
                },
            )
            line["grams"] += grams
            line["measures"].add((item.measure_label, item.measure_grams) if item.measure_grams else ("", None))
            line["from_recipe"] = line["from_recipe"] or from_recipe

        for item in items:
            if item.grams <= 0:
                raise ShoppingError("grams")
            recipe = recipes.get(item.ref) if item.ref.startswith("r:") else None
            if item.ref.startswith("r:") and recipe is None:
                if item.name not in missing:
                    missing.append(item.name)
                add(item, item.grams, False)
                continue
            if recipe is None:
                add(item, item.grams, False)
                continue
            if recipe.yield_grams <= 0:
                raise ShoppingError("yield_grams")
            share = item.grams / recipe.yield_grams
            for ingredient in recipe.ingredients:
                add(ingredient, ingredient.grams * share, True)

        order = {code: index for index, code in enumerate(group_order)}
        grouped: dict[str, list[ShoppingLine]] = {}
        for ref, line in totals.items():
            grams = line["grams"] * days
            measure_label, measure_count = "", None
            if len(line["measures"]) == 1:
                label, measure_grams = next(iter(line["measures"]))
                if measure_grams:
                    measure_label, measure_count = label, max(_up(grams / measure_grams, HALF), HALF)
            grouped.setdefault(line["group"], []).append(
                ShoppingLine(ref, line["name"], _up(grams, ONE), measure_label, measure_count, line["from_recipe"])
            )
        codes = sorted(grouped, key=lambda code: (code == "", order.get(code, len(order)), code))
        groups = tuple(
            ShoppingGroup(code, tuple(sorted(grouped[code], key=lambda line: (line.name.casefold(), line.ref))))
            for code in codes
        )
    return ShoppingList(days, groups, tuple(missing))
