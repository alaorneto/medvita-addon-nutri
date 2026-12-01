"""WHO growth z-scores and percentiles by the LMS method, and their classification (RF-11, RF-35, RN-01). Pure.

The LMS tables are the official WHO files in ``refdata/who_growth`` (README with the URL and the
SHA-256 of each one), read in memory once. Below 1857 days the WHO Child Growth Standards 2006 (by
day); from 61 months the WHO Growth Reference 2007 (by month, interpolated). The z-score is
``((X/M)^L - 1) / (L·S)`` (``ln(X/M)/S`` when ``L = 0``), with the WHO restriction beyond ±3 for the
weight-based indicators. The classification follows the cut-offs used by SISVAN (Ministério da
Saúde, 2011); like the body composition, it is ``checked=False`` until the G1 gate.
"""

from __future__ import annotations

import functools
import math
from collections.abc import Mapping
from decimal import Decimal, localcontext
from pathlib import Path
from typing import Any

from django.utils.translation import gettext_lazy as _

from .registry import CONTEXT, FormulaError, FormulaSpec, decimal, register

TABLES = Path(__file__).resolve().parents[1] / "refdata" / "who_growth"
DAYS_PER_MONTH = Decimal("30.4375")
STANDARDS_LAST_DAY = 1856  # the 2006 standards run from day 0 to day 1856 (about 61 months)
REFERENCE_FIRST_MONTH = 61
WEIGHT_BASED = ("weight_for_age", "bmi_for_age", "weight_for_length", "weight_for_height")

INDICATORS = {
    "weight_for_age": (_("Peso para idade"), "weight_kg"),
    "height_for_age": (_("Estatura para idade"), "height_cm"),
    "bmi_for_age": (_("IMC para idade"), "bmi"),
    "weight_for_length": (_("Peso para comprimento"), "weight_kg"),
    "weight_for_height": (_("Peso para estatura"), "weight_kg"),
    "head_circumference_for_age": (_("Perímetro cefálico para idade"), "head_cm"),
}
# Indicator -> (file of the 2006 standards, file of the 2007 reference); the sex goes in the name.
FILES = {
    "weight_for_age": ("wfa_{sex}_0_5", "wfa_{sex}_5_10"),
    "height_for_age": ("lhfa_{sex}_0_5", "hfa_{sex}_5_19"),
    "bmi_for_age": ("bfa_{sex}_0_5", "bfa_{sex}_5_19"),
    "head_circumference_for_age": ("hcfa_{sex}_0_5", None),
    "weight_for_length": ("wfl_{sex}", None),
    "weight_for_height": ("wfh_{sex}", None),
}
SEX_FILE = {"male": "boys", "female": "girls"}


@functools.cache
def table(name: str) -> tuple[tuple[Decimal, Decimal, Decimal, Decimal], ...]:
    """The rows ``(x, L, M, S)`` of a WHO file, as read from disk (cached for the process)."""
    lines = (TABLES / f"{name}.csv").read_text(encoding="utf-8").splitlines()
    return tuple(tuple(Decimal(cell) for cell in line.split(";")) for line in lines[1:] if line)


def _interpolate(rows, x: Decimal) -> tuple[Decimal, Decimal, Decimal]:
    first, last = rows[0][0], rows[-1][0]
    if not first <= x <= last:
        raise FormulaError(str(_("Fora da faixa da tabela da OMS.")))
    low = max((row for row in rows if row[0] <= x), key=lambda row: row[0])
    if low[0] == x:
        return low[1], low[2], low[3]
    high = min((row for row in rows if row[0] > x), key=lambda row: row[0])
    share = (x - low[0]) / (high[0] - low[0])
    return tuple(low[i] + (high[i] - low[i]) * share for i in (1, 2, 3))  # type: ignore[return-value]


def lms(indicator: str, *, sex: str, age_days: int | None = None, length_cm: Decimal | None = None):
    """``(L, M, S)`` of the indicator at the age (or length/height) and sex; ``FormulaError`` outside the tables."""
    if sex not in SEX_FILE:
        raise FormulaError(str(_("Sexo do paciente não informado.")))
    standards, reference = FILES[indicator]
    suffix = SEX_FILE[sex]
    if indicator in ("weight_for_length", "weight_for_height"):
        if length_cm is None:
            raise FormulaError(str(_("Falta a estatura.")))
        return _interpolate(table(standards.format(sex=suffix)), Decimal(length_cm))
    if age_days is None or age_days < 0:
        raise FormulaError(str(_("Falta a idade.")))
    if age_days <= STANDARDS_LAST_DAY:
        return _interpolate(table(standards.format(sex=suffix)), Decimal(age_days))
    if reference is None:
        raise FormulaError(str(_("A OMS só tem este indicador até 5 anos.")))
    rows = table(reference.format(sex=suffix))
    months = Decimal(age_days) / DAYS_PER_MONTH
    # A whole day of rounding (1/30 of a month) at either end still reads the first or the last month.
    months = min(
        max(months, Decimal(REFERENCE_FIRST_MONTH)), rows[-1][0] if months - rows[-1][0] < Decimal("0.04") else months
    )
    return _interpolate(rows, months)


def _measure_at(l_value: Decimal, m: Decimal, s: Decimal, z: int) -> Decimal:
    if l_value == 0:
        return m * (s * z).exp()
    return m * (Decimal(1) + l_value * s * z) ** (Decimal(1) / l_value)


def _zscore(values: Mapping[str, Any]) -> Decimal:
    indicator = values["indicator"]
    measure = decimal(values["value"], "value")
    l_value, m, s = lms(
        indicator,
        sex=values["sex"],
        age_days=None if values.get("age_days") in (None, "") else int(values["age_days"]),
        length_cm=None if values.get("length_cm") in (None, "") else decimal(values["length_cm"], "length_cm"),
    )
    if l_value == 0:
        z = (measure / m).ln() / s
    else:
        z = ((measure / m) ** l_value - Decimal(1)) / (l_value * s)
    if indicator in WEIGHT_BASED and abs(z) > 3:
        # WHO restriction beyond ±3: the distance to the 3rd SD in units of the 2nd-to-3rd SD distance.
        if z > 3:
            sd3, sd2 = _measure_at(l_value, m, s, 3), _measure_at(l_value, m, s, 2)
            z = Decimal(3) + (measure - sd3) / (sd3 - sd2)
        else:
            sd3, sd2 = _measure_at(l_value, m, s, -3), _measure_at(l_value, m, s, -2)
            z = Decimal(-3) + (measure - sd3) / (sd2 - sd3)
    return z


def _zscore_applies(values: Mapping[str, Any]) -> str | None:
    if values.get("indicator") not in INDICATORS:
        return str(_("Indicador desconhecido."))
    if values.get("value") in (None, ""):
        return str(_("Falta a medida."))
    return None


ZSCORE = register(
    FormulaSpec(
        code="growth.who_zscore",
        version=1,
        kind="growth",
        label=_("Escore-z pelas curvas da OMS (LMS)"),
        citation="WHO Multicentre Growth Reference Study Group. WHO Child Growth Standards: Methods and development. "
        "Geneva: WHO, 2006; de Onis M et al. Development of a WHO growth reference for school-aged children and "
        "adolescents. Bull World Health Organ 2007;85:660-7.",
        inputs=("indicator", "sex", "age_days", "length_cm", "value"),
        applies=_zscore_applies,
        compute=_zscore,
        checked=True,  # the LMS tables are the official WHO files, conferidos pelo SHA-256
    )
)


def zscore(indicator: str, *, sex: str, value: Decimal, age_days: int | None = None, length_cm: Decimal | None = None):
    """The WHO z-score, unrounded (``FormulaError`` with the reason outside the tables)."""
    return ZSCORE.evaluate(
        {"indicator": indicator, "sex": sex, "age_days": age_days, "length_cm": length_cm, "value": value}
    )


def percentile(z: Decimal) -> Decimal:
    """The percentile of a z-score (normal distribution), one decimal; only for display, never in a calculation."""
    with localcontext(CONTEXT):
        value = Decimal(str(50 * (1 + math.erf(float(z) / math.sqrt(2)))))
    return value.quantize(Decimal("0.1"))


# SISVAN cut-offs (Ministério da Saúde, 2011): (upper bound of z inclusive, code, label); the last has no bound.
_BMI_0_5 = (
    (Decimal("-3"), "severe_thinness", _("Magreza acentuada")),
    (Decimal("-2"), "thinness", _("Magreza")),
    (Decimal("1"), "normal", _("Eutrofia")),
    (Decimal("2"), "overweight_risk", _("Risco de sobrepeso")),
    (Decimal("3"), "overweight", _("Sobrepeso")),
    (None, "obesity", _("Obesidade")),
)
_BMI_5_19 = (
    (Decimal("-3"), "severe_thinness", _("Magreza acentuada")),
    (Decimal("-2"), "thinness", _("Magreza")),
    (Decimal("1"), "normal", _("Eutrofia")),
    (Decimal("2"), "overweight", _("Sobrepeso")),
    (Decimal("3"), "obesity", _("Obesidade")),
    (None, "severe_obesity", _("Obesidade grave")),
)
_WEIGHT_FOR_AGE = (
    (Decimal("-3"), "very_low_weight", _("Muito baixo peso para a idade")),
    (Decimal("-2"), "low_weight", _("Baixo peso para a idade")),
    (Decimal("2"), "adequate_weight", _("Peso adequado para a idade")),
    (None, "high_weight", _("Peso elevado para a idade")),
)
_HEIGHT_FOR_AGE = (
    (Decimal("-3"), "very_low_height", _("Muito baixa estatura para a idade")),
    (Decimal("-2"), "low_height", _("Baixa estatura para a idade")),
    (None, "adequate_height", _("Estatura adequada para a idade")),
)
_HEAD = (
    (Decimal("-2"), "below", _("Abaixo do esperado")),
    (Decimal("2"), "expected", _("Esperado para a idade")),
    (None, "above", _("Acima do esperado")),
)


def classify(indicator: str, z: Decimal, *, age_months: int) -> tuple[str, str]:
    """The SISVAN class of a z-score: ``(code, label)``. A bound belongs to the class below it, except at −3 and −2."""
    if indicator in ("bmi_for_age", "weight_for_length", "weight_for_height"):
        cuts = _BMI_0_5 if age_months < 60 else _BMI_5_19
    elif indicator == "weight_for_age":
        cuts = _WEIGHT_FOR_AGE
    elif indicator == "height_for_age":
        cuts = _HEIGHT_FOR_AGE
    else:
        cuts = _HEAD
    for bound, code, label in cuts:
        if bound is None:
            return code, str(label)
        # Below -3 and -2 the class is strict (z < bound); from -2 up a bound is inclusive (z <= bound).
        if (bound <= -2 and z < bound) or (bound > -2 and z <= bound):
            return code, str(label)
    raise AssertionError("unreachable")


def indicators_for(age_months: int, *, height_cm: Decimal | None = None) -> tuple[str, ...]:
    """The indicators that apply at an age (and stature): the WHO tables only go so far."""
    found = ["bmi_for_age", "height_for_age"] if age_months < 228 else []
    if age_months <= 120:
        found.insert(0, "weight_for_age")
    if age_months < 61:
        found.append("head_circumference_for_age")
        if age_months < 24 and height_cm is not None and Decimal(45) <= height_cm <= Decimal(110):
            found.append("weight_for_length")
        elif age_months >= 24 and height_cm is not None and Decimal(65) <= height_cm <= Decimal(120):
            found.append("weight_for_height")
    return tuple(found)
