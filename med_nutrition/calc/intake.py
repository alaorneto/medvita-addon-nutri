"""Grams of a survey item per day (RF-07): the household measure and the frequency of the questionnaire.

A food frequency questionnaire item is eaten ``times`` per day, week or month: its daily mean is
``grams × times ÷ days of the period`` (week 7, month 30). A recall or a habitual day is ``times=1``
per day. Pure module: values in, ``Decimal`` out, unrounded.
"""

from __future__ import annotations

from decimal import Decimal, localcontext

from .registry import CONTEXT

PERIOD_DAYS = {"day": Decimal(1), "week": Decimal(7), "month": Decimal(30)}
MAX_TIMES = 50


class IntakeError(ValueError):
    """An amount, a measure or a frequency that cannot be used; ``field`` names it."""

    def __init__(self, field: str, reason: str) -> None:
        super().__init__(f"{field}: {reason}")
        self.field = field
        self.reason = reason


def item_grams(quantity: Decimal, measure_grams: Decimal | None = None) -> Decimal:
    """The grams of the item: ``quantity`` measures of ``measure_grams``, or ``quantity`` grams without a measure."""
    with localcontext(CONTEXT):
        amount = Decimal(quantity)
        if not amount.is_finite() or amount <= 0:
            raise IntakeError("quantity", "positive")
        if measure_grams is None:
            return amount
        grams = Decimal(measure_grams)
        if not grams.is_finite() or grams <= 0:
            raise IntakeError("measure", "positive")
        return amount * grams


def daily_grams(grams: Decimal, times: int = 1, period: str = "day") -> Decimal:
    """The mean grams per day of an item eaten ``times`` per ``period``."""
    if period not in PERIOD_DAYS:
        raise IntakeError("period", "unknown")
    if type(times) is not int or not 1 <= times <= MAX_TIMES:
        raise IntakeError("times", "range")
    with localcontext(CONTEXT):
        return Decimal(grams) * times / PERIOD_DAYS[period]
