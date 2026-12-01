"""Substitutes of a plan item (RF-18): the same energy in another food, rounded to a household measure.

By group the candidates share the item's food group and must land within ±10 % of its energy after
the rounding; by energy (``kcal``) the candidates are the foods the professional searched for, with
the same rounding and the difference shown. Quantities of a measure are rounded to halves (at least
one half); without a measure, grams are rounded to 5 g. Pure module: values in, frozen DTOs out.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal, localcontext

from .registry import CONTEXT

HUNDRED = Decimal(100)
HALF = Decimal("0.5")
FIVE = Decimal(5)
TOLERANCE = Decimal("0.10")


@dataclass(frozen=True, slots=True)
class Candidate:
    ref: str
    name: str
    group_code: str
    energy_per_100g: Decimal | None
    # ``(measure_key, label, grams)``; ``measure_key`` is ``"serving"`` or a measure sysid.
    measures: tuple[tuple[str, str, Decimal], ...] = ()


@dataclass(frozen=True, slots=True)
class Suggestion:
    ref: str
    name: str
    measure_key: str
    measure_label: str
    measure_grams: Decimal | None
    quantity: Decimal
    grams: Decimal
    kcal: Decimal
    diff_kcal: Decimal


def _round_to(value: Decimal, step: Decimal) -> Decimal:
    rounded = (value / step).quantize(Decimal(1), rounding=ROUND_HALF_EVEN) * step
    return max(rounded, step)


def _options(candidate: Candidate, target: Decimal) -> list[tuple[str, str, Decimal | None, Decimal, Decimal]]:
    energy = Decimal(candidate.energy_per_100g)
    raw = target * HUNDRED / energy
    options = []
    for key, label, grams in candidate.measures:
        if grams and grams > 0:
            quantity = _round_to(raw / Decimal(grams), HALF)
            options.append((key, label, Decimal(grams), quantity, quantity * Decimal(grams)))
    if not options:
        grams = _round_to(raw, FIVE)
        options.append(("", "", None, grams, grams))
    return options


def suggest(
    *,
    target_kcal: Decimal,
    candidates: Iterable[Candidate],
    exclude_ref: str = "",
    tolerance: Decimal | None = TOLERANCE,
    limit: int = 10,
) -> tuple[Suggestion, ...]:
    """The candidates that give ``target_kcal`` in a household measure, closest first.

    With ``tolerance`` (by group) a candidate whose rounded energy is farther than that share of the
    target is left out; ``None`` (by energy) keeps every candidate and shows the difference.
    """
    found = []
    with localcontext(CONTEXT):
        target = Decimal(target_kcal)
        if target <= 0:
            return ()
        for candidate in candidates:
            if candidate.ref == exclude_ref or not candidate.energy_per_100g or candidate.energy_per_100g <= 0:
                continue
            energy = Decimal(candidate.energy_per_100g)
            best = None
            for key, label, measure_grams, quantity, grams in _options(candidate, target):
                kcal = grams * energy / HUNDRED
                diff = kcal - target
                if best is None or abs(diff) < abs(best[-1]):
                    best = (key, label, measure_grams, quantity, grams, kcal, diff)
            if best is None:
                continue
            if tolerance is not None and abs(best[-1]) > target * tolerance:
                continue
            key, label, measure_grams, quantity, grams, kcal, diff = best
            found.append(
                Suggestion(
                    candidate.ref,
                    candidate.name,
                    key,
                    label,
                    measure_grams,
                    quantity,
                    grams,
                    kcal.quantize(Decimal(1)),
                    diff.quantize(Decimal(1)),
                )
            )
    found.sort(key=lambda item: (abs(item.diff_kcal), item.name, item.ref))
    return tuple(found[:limit])
