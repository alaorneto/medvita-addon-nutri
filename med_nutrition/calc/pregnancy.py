"""Gestational age, weight gain by the IOM 2009 and the energy addition by trimester (RF-33, RN-04). Pure.

The ranges come from the secondary literature (decision of 2026-12-01): ``checked=False`` until the G1 gate.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from django.utils.translation import gettext_lazy as _

from .registry import FormulaError, FormulaSpec, decimal, register

# IOM 2009, single pregnancy: (lowest pre-pregnancy BMI of the class, code, total gain low, high,
# weekly gain in the 2nd and 3rd trimesters low, high).
IOM_SINGLE = (
    ("0", "underweight", "12.5", "18", "0.44", "0.58"),
    ("18.5", "normal", "11.5", "16", "0.35", "0.50"),
    ("25", "overweight", "7", "11.5", "0.23", "0.33"),
    ("30", "obesity", "5", "9", "0.17", "0.27"),
)
# IOM 2009, twins (provisional guidelines): no recommendation below 18.5.
IOM_TWINS = (
    ("18.5", "normal", "17", "25"),
    ("25", "overweight", "14", "23"),
    ("30", "obesity", "11", "19"),
)
# IOM/DRI 2005: kcal per day added in each trimester.
ENERGY_ADD = {"t1": Decimal(0), "t2": Decimal(340), "t3": Decimal(452)}


@dataclass(frozen=True, slots=True)
class GestationalAge:
    days: int

    @property
    def weeks(self) -> int:
        return self.days // 7

    @property
    def trimester(self) -> str:
        return "t1" if self.weeks < 14 else ("t2" if self.weeks < 28 else "t3")

    def __str__(self) -> str:
        return f"{self.weeks}s{self.days % 7}d"


def gestational_age(
    *, on: date, lmp: date | None = None, ultrasound_date: date | None = None, ultrasound_weeks: Decimal | None = None
) -> GestationalAge:
    """By the ultrasound when given (weeks at the exam plus the days since), else by the last menstrual period."""
    if ultrasound_date is not None and ultrasound_weeks is not None:
        days = int(Decimal(ultrasound_weeks) * 7) + (on - ultrasound_date).days
    elif lmp is not None:
        days = (on - lmp).days
    else:
        raise FormulaError(str(_("Informe a data da última menstruação ou o ultrassom.")))
    if not 0 <= days <= 45 * 7:
        raise FormulaError(str(_("Idade gestacional fora do possível: confira as datas.")))
    return GestationalAge(days)


def _gain(values: Mapping[str, Any]) -> Decimal:
    """The index of the IOM class of the pre-pregnancy BMI (0 = underweight ... 3 = obesity)."""
    bmi = decimal(values["pre_pregnancy_bmi"], "pre_pregnancy_bmi")
    return Decimal(sum(1 for bound in (Decimal("18.5"), Decimal(25), Decimal(30)) if bmi >= bound))


IOM_2009 = register(
    FormulaSpec(
        "pregnancy.iom_2009",
        1,
        "pregnancy",
        _("Ganho de peso na gestação (IOM 2009)"),
        "Institute of Medicine and National Research Council. Weight Gain During Pregnancy: Reexamining the "
        "Guidelines. Washington: National Academies Press, 2009.",
        ("pre_pregnancy_bmi",),
        lambda values: (
            None if values.get("pre_pregnancy_bmi") not in (None, "") else str(_("Falta o IMC pré-gestacional."))
        ),
        _gain,
        constants=(IOM_SINGLE, IOM_TWINS),
    )
)


@dataclass(frozen=True, slots=True)
class GainTarget:
    bmi_class: str
    total_low: Decimal
    total_high: Decimal
    weekly_low: Decimal | None
    weekly_high: Decimal | None


def gain_target(pre_pregnancy_bmi: Decimal, *, twins: bool = False) -> GainTarget | None:
    """RN-04: the IOM range of total gain (and weekly gain from the 2nd trimester); ``None`` for twins below 18.5."""
    index = int(IOM_2009.evaluate({"pre_pregnancy_bmi": pre_pregnancy_bmi}))
    if twins:
        if index == 0:
            return None
        _bound, code, low, high = IOM_TWINS[index - 1]
        return GainTarget(code, Decimal(low), Decimal(high), None, None)
    _bound, code, low, high, week_low, week_high = IOM_SINGLE[index]
    return GainTarget(code, Decimal(low), Decimal(high), Decimal(week_low), Decimal(week_high))


def expected_gain(target: GainTarget, weeks: int) -> tuple[Decimal, Decimal]:
    """The range of expected cumulative gain at a week: 0.5 to 2 kg in the 1st trimester, then the weekly rate."""
    first_low, first_high = Decimal("0.5"), Decimal(2)
    if weeks <= 13:
        share = Decimal(weeks) / Decimal(13)
        return (first_low * share).quantize(Decimal("0.1")), (first_high * share).quantize(Decimal("0.1"))
    if target.weekly_low is None:
        share = Decimal(weeks) / Decimal(40)
        return (target.total_low * share).quantize(Decimal("0.1")), (target.total_high * share).quantize(Decimal("0.1"))
    extra = Decimal(weeks - 13)
    return (
        (first_low + target.weekly_low * extra).quantize(Decimal("0.1")),
        (first_high + target.weekly_high * extra).quantize(Decimal("0.1")),
    )


def _energy_add(values: Mapping[str, Any]) -> Decimal:
    return ENERGY_ADD[values["trimester"]]


ENERGY = register(
    FormulaSpec(
        "pregnancy.energy_add",
        1,
        "pregnancy",
        _("Acréscimo energético por trimestre (IOM 2005)"),
        "Institute of Medicine. Dietary Reference Intakes for Energy, Carbohydrate, Fiber, Fat, Fatty Acids, "
        "Cholesterol, Protein, and Amino Acids. Washington: National Academies Press, 2005.",
        ("trimester",),
        lambda values: None if values.get("trimester") in ENERGY_ADD else str(_("Trimestre desconhecido.")),
        _energy_add,
        constants=tuple(sorted((key, str(value)) for key, value in ENERGY_ADD.items())),
    )
)
