"""How the pages say a value and its change (#104): "71 kg", "−2 kg", "2 kg a menos". Pure text, no reads.

The numbers come from the services, already rounded where the domain rounds; nothing is computed here
beyond the difference between two of them.
"""

from __future__ import annotations

from collections.abc import Iterable
from decimal import Decimal
from typing import Any

from django.utils.formats import number_format
from django.utils.translation import gettext

from .calc import growth
from .calc.anthropometry import ADULT_CLASSES


def number(value: Any) -> str:
    """A number in the page's language without trailing zeros: ``71``, ``23,2``, ``1.800``."""
    if value is None:
        return "—"
    amount = Decimal(str(value)).normalize()
    if amount == amount.to_integral_value():
        amount = amount.quantize(Decimal(1))
    return number_format(amount, use_l10n=True, force_grouping=True)


def quantity(value: Any, unit: str) -> str:
    """``71 kg``, ``21,4%``; a dash without a value."""
    if value is None:
        return "—"
    return f"{number(value)}{'' if unit == '%' else ' '}{unit}".strip()


def difference(now: Any, before: Any) -> Decimal | None:
    if now is None or before is None:
        return None
    return Decimal(now) - Decimal(before)


def signed(delta: Decimal | None, unit: str = "") -> str:
    """The change of a table cell: ``−2 kg``, ``+1,5 cm``, ``Igual``; a dash when there is nothing to compare."""
    if delta is None:
        return "—"
    if delta == 0:
        return gettext("Igual")
    sign = "+" if delta > 0 else "−"
    return sign + quantity(abs(delta), unit)


def change(delta: Decimal, unit: str) -> str:
    """The change in a sentence: ``2 kg a menos``, ``1,5 cm a mais``, ``igual``."""
    if delta == 0:
        return gettext("igual")
    amount = quantity(abs(delta), unit)
    if delta < 0:
        return gettext("%(amount)s a menos") % {"amount": amount}
    return gettext("%(amount)s a mais") % {"amount": amount}


def bmi_label(bmi_class: str, zscore: Decimal | None, age_months: int) -> str:
    """The class of the BMI in words: the WHO curve's below 19 years, the adult one from then on."""
    if not bmi_class:
        return ""
    if zscore is not None:
        return growth.classify("bmi_for_age", zscore, age_months=age_months)[1]
    return next((str(label) for _low, code, label in ADULT_CLASSES if code == bmi_class), "")


def standing(headers: Iterable[Any]) -> list[Any]:
    """The finalized assessments that still stand, oldest first: one that a finalized one corrected is left out."""
    final = [item for item in headers if item.status == "final"]
    corrected = {item.supersedes_id for item in final if item.supersedes_id}
    return sorted((item for item in final if item.sysid not in corrected), key=lambda item: item.assessed_at)


def fat_difference(now: Any, before: Any) -> Decimal | None:
    """The change of the body fat between two assessments, only when both used the same protocol: a skinfold
    protocol and a bioimpedance, or two equations, do not measure the same thing."""
    if now is None or before is None or now.fat_protocol != before.fat_protocol:
        return None
    return difference(now.fat_percent, before.fat_percent)


def age(days: int, months: int) -> str:
    """An age as a person says it: ``12 dias``, ``8 meses``, ``10 anos e 3 meses``."""
    if months < 1:
        return gettext("%(days)s dias") % {"days": days}
    years, rest = divmod(months, 12)
    month_text = gettext("1 mês") if rest == 1 else gettext("%(months)s meses") % {"months": rest}
    if not years:
        return month_text
    year_text = gettext("1 ano") if years == 1 else gettext("%(years)s anos") % {"years": years}
    return gettext("%(years)s e %(months)s") % {"years": year_text, "months": month_text} if rest else year_text
