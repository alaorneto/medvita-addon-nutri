"""Anthropometric measures, BMI and the adult BMI classification (RF-09, RN-01). Pure.

``bmi_classification`` is the one place that classifies a BMI: below 228 months (19 years) it uses
the WHO BMI-for-age z-score (``growth.py``), from 228 months on the WHO adult cut-offs.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from django.utils.translation import gettext_lazy as _

from .registry import FormulaSpec, decimal, register

ADULT_MONTHS = 228

# The measures a professional records, with the valid range (plan, section 8.3) and the unit.
MEASURES: dict[str, tuple[Any, str, Decimal, Decimal]] = {
    "weight_kg": (_("Peso"), "kg", Decimal("0.3"), Decimal("500")),
    "height_cm": (_("Estatura"), "cm", Decimal("20"), Decimal("260")),
    "waist_cm": (_("Cintura"), "cm", Decimal("10"), Decimal("300")),
    "hip_cm": (_("Quadril"), "cm", Decimal("10"), Decimal("300")),
    "arm_cm": (_("Braço"), "cm", Decimal("5"), Decimal("100")),
    "calf_cm": (_("Panturrilha"), "cm", Decimal("5"), Decimal("100")),
    "neck_cm": (_("Pescoço"), "cm", Decimal("5"), Decimal("100")),
    "head_cm": (_("Perímetro cefálico"), "cm", Decimal("20"), Decimal("70")),
    "skinfold_triceps_mm": (_("Dobra tricipital"), "mm", Decimal("1"), Decimal("80")),
    "skinfold_biceps_mm": (_("Dobra bicipital"), "mm", Decimal("1"), Decimal("80")),
    "skinfold_subscapular_mm": (_("Dobra subescapular"), "mm", Decimal("1"), Decimal("80")),
    "skinfold_suprailiac_mm": (_("Dobra suprailíaca"), "mm", Decimal("1"), Decimal("80")),
    "skinfold_abdominal_mm": (_("Dobra abdominal"), "mm", Decimal("1"), Decimal("80")),
    "skinfold_thigh_mm": (_("Dobra da coxa"), "mm", Decimal("1"), Decimal("80")),
    "skinfold_chest_mm": (_("Dobra peitoral"), "mm", Decimal("1"), Decimal("80")),
    "skinfold_midaxillary_mm": (_("Dobra axilar média"), "mm", Decimal("1"), Decimal("80")),
    "skinfold_calf_mm": (_("Dobra da panturrilha"), "mm", Decimal("1"), Decimal("80")),
    "diameter_humerus_cm": (_("Diâmetro do úmero"), "cm", Decimal("2"), Decimal("15")),
    "diameter_femur_cm": (_("Diâmetro do fêmur"), "cm", Decimal("2"), Decimal("20")),
    "diameter_wrist_cm": (_("Diâmetro do punho"), "cm", Decimal("2"), Decimal("15")),
}


class MeasureError(ValueError):
    def __init__(self, code: str, reason: str) -> None:
        super().__init__(f"{code}: {reason}")
        self.code = code
        self.reason = reason


def check_measure(code: str, value: Any) -> Decimal:
    """The measure as a ``Decimal`` within its valid range; ``MeasureError`` (unknown, not_a_number, out_of_range)."""
    if code not in MEASURES:
        raise MeasureError(code, "unknown")
    try:
        number = decimal(value, code)
    except ValueError:
        raise MeasureError(code, "not_a_number") from None
    _label, _unit, low, high = MEASURES[code]
    if not low <= number <= high or number.as_tuple().exponent < -2:
        raise MeasureError(code, "out_of_range")
    return number


def _needs(values: Mapping[str, Any], *names: str) -> str | None:
    missing = [name for name in names if values.get(name) in (None, "")]
    if missing:
        labels = ", ".join(str(MEASURES[name][0]) if name in MEASURES else name for name in missing)
        return str(_("Falta: %(fields)s.") % {"fields": labels})
    return None


def _bmi(values: Mapping[str, Any]) -> Decimal:
    weight = decimal(values["weight_kg"], "weight_kg")
    height = decimal(values["height_cm"], "height_cm") / Decimal(100)
    return weight / (height * height)


BMI = register(
    FormulaSpec(
        code="bmi.quetelet",
        version=1,
        kind="bmi",
        label=_("Índice de massa corporal (Quetelet)"),
        citation="Quetelet A. Sur l'homme et le développement de ses facultés. Paris, 1835; WHO. Obesity: preventing "
        "and managing the global epidemic. WHO Technical Report Series 894, 2000.",
        inputs=("weight_kg", "height_cm"),
        applies=lambda values: _needs(values, "weight_kg", "height_cm"),
        compute=_bmi,
    )
)

# WHO adult cut-offs (TRS 894, 2000): (lower bound inclusive, code, label).
ADULT_CLASSES = (
    (Decimal("0"), "underweight", _("Baixo peso")),
    (Decimal("18.5"), "normal", _("Eutrofia")),
    (Decimal("25"), "overweight", _("Sobrepeso")),
    (Decimal("30"), "obesity_1", _("Obesidade grau I")),
    (Decimal("35"), "obesity_2", _("Obesidade grau II")),
    (Decimal("40"), "obesity_3", _("Obesidade grau III")),
)


def _adult_class(values: Mapping[str, Any]) -> Decimal:
    """The index of the WHO adult class of the BMI (0 = underweight ... 5 = obesity grade III)."""
    bmi = decimal(values["bmi"], "bmi")
    bounds = (Decimal("18.5"), Decimal("25"), Decimal("30"), Decimal("35"), Decimal("40"))
    return Decimal(sum(1 for bound in bounds if bmi >= bound))


def _adult_applies(values: Mapping[str, Any]) -> str | None:
    missing = _needs(values, "bmi", "age_months")
    if missing:
        return missing
    if int(values["age_months"]) < ADULT_MONTHS:
        return str(_("Abaixo de 19 anos: classificação pelo escore-z de IMC para idade."))
    return None


BMI_ADULT = register(
    FormulaSpec(
        code="bmi.who_adult",
        version=1,
        kind="bmi_class",
        label=_("Classificação do IMC de adultos (OMS)"),
        citation="WHO. Obesity: preventing and managing the global epidemic. WHO Technical Report Series 894, 2000.",
        inputs=("bmi", "age_months"),
        applies=_adult_applies,
        compute=_adult_class,
    )
)


@dataclass(frozen=True, slots=True)
class BmiClass:
    code: str
    label: str
    zscore: Decimal | None
    regime: str  # "adult" or "who_zscore"


def round_bmi(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.1"))


def bmi_classification(*, age_months: int, sex: str, bmi: Decimal, age_days: int | None = None) -> BmiClass:
    """RN-01: adults by the WHO cut-offs; below 228 months by the WHO BMI-for-age z-score (SISVAN classes)."""
    if age_months >= ADULT_MONTHS:
        index = int(BMI_ADULT.evaluate({"bmi": bmi, "age_months": age_months}))
        _low, code, label = ADULT_CLASSES[index]
        return BmiClass(code, str(label), None, "adult")
    from .growth import classify, zscore

    z = zscore(
        "bmi_for_age", sex=sex, age_days=age_days if age_days is not None else round(age_months * 30.4375), value=bmi
    )
    code, label = classify("bmi_for_age", z, age_months=age_months)
    return BmiClass(code, label, z, "who_zscore")
