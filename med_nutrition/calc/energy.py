"""Basal metabolic rate, activities in METs and total energy expenditure (RF-14, RF-15, RN-02, RN-03). Pure.

**The coefficients come from the secondary literature** (decision of 2026-12-01): every formula is
``checked=False`` until the G1 gate. ``tee.sum`` keeps the four parts apart (RN-03): BMR × activity
factor, the activities in METs, and the clinical adjustments (pregnancy, among others).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, localcontext
from functools import lru_cache
from pathlib import Path
from typing import Any

from django.utils.translation import gettext_lazy as _

from .registry import CONTEXT, FormulaError, FormulaSpec, decimal, register

METS_FILE = Path(__file__).resolve().parents[1] / "refdata" / "mets_v1.csv"
# Activity factors offered by the form (label, value): the professional may type another.
ACTIVITY_FACTORS = (
    ("sedentary", _("Sedentário"), Decimal("1.2")),
    ("light", _("Levemente ativo"), Decimal("1.375")),
    ("moderate", _("Moderadamente ativo"), Decimal("1.55")),
    ("intense", _("Muito ativo"), Decimal("1.725")),
    ("extreme", _("Extremamente ativo"), Decimal("1.9")),
)


def _years(values: Mapping[str, Any]) -> Decimal:
    return Decimal(int(values["age_months"])) / Decimal(12)


def _base(values: Mapping[str, Any], *names: str, adult: bool = True) -> str | None:
    if values.get("sex") not in ("male", "female"):
        return str(_("Sexo do paciente não informado."))
    missing = [name for name in names if values.get(name) in (None, "")]
    if missing:
        labels = {
            "weight_kg": _("peso"),
            "height_cm": _("estatura"),
            "lean_mass_kg": _("massa magra"),
            "pa_level": _("nível de atividade"),
        }
        return str(_("Falta: %(fields)s.") % {"fields": ", ".join(str(labels.get(name, name)) for name in missing)})
    if adult and int(values.get("age_months") or 0) < 18 * 12:
        return str(_("Fórmula de adultos (a partir de 18 anos)."))
    return None


def _w(values):
    return decimal(values["weight_kg"], "weight_kg")


def _h(values):
    return decimal(values["height_cm"], "height_cm")


def _hb1919(values: Mapping[str, Any]) -> Decimal:
    if values["sex"] == "male":
        return (
            Decimal("66.4730")
            + Decimal("13.7516") * _w(values)
            + Decimal("5.0033") * _h(values)
            - Decimal("6.7550") * _years(values)
        )
    return (
        Decimal("655.0955")
        + Decimal("9.5634") * _w(values)
        + Decimal("1.8496") * _h(values)
        - Decimal("4.6756") * _years(values)
    )


def _hb1984(values: Mapping[str, Any]) -> Decimal:
    if values["sex"] == "male":
        return (
            Decimal("88.362")
            + Decimal("13.397") * _w(values)
            + Decimal("4.799") * _h(values)
            - Decimal("5.677") * _years(values)
        )
    return (
        Decimal("447.593")
        + Decimal("9.247") * _w(values)
        + Decimal("3.098") * _h(values)
        - Decimal("4.330") * _years(values)
    )


def _mifflin(values: Mapping[str, Any]) -> Decimal:
    base = Decimal(10) * _w(values) + Decimal("6.25") * _h(values) - Decimal(5) * _years(values)
    return base + (Decimal(5) if values["sex"] == "male" else Decimal(-161))


def _cunningham(values: Mapping[str, Any]) -> Decimal:
    return Decimal(500) + Decimal(22) * decimal(values["lean_mass_kg"], "lean_mass_kg")


def _katch(values: Mapping[str, Any]) -> Decimal:
    return Decimal(370) + Decimal("21.6") * decimal(values["lean_mass_kg"], "lean_mass_kg")


# FAO/WHO/UNU 2004 (from Schofield), BMR by weight: (sex, first year of the band, slope, intercept).
FAO_TABLE = (
    ("male", 0, "59.512", "-30.4"),
    ("male", 3, "22.706", "504.3"),
    ("male", 10, "17.686", "658.2"),
    ("male", 18, "15.057", "692.2"),
    ("male", 30, "11.472", "873.1"),
    ("male", 60, "11.711", "587.7"),
    ("female", 0, "58.317", "-31.1"),
    ("female", 3, "20.315", "485.9"),
    ("female", 10, "13.384", "692.6"),
    ("female", 18, "14.818", "486.6"),
    ("female", 30, "8.126", "845.6"),
    ("female", 60, "9.082", "658.5"),
)


def _fao(values: Mapping[str, Any]) -> Decimal:
    years = int(values["age_months"]) // 12
    _sex, _start, slope, intercept = [row for row in FAO_TABLE if row[0] == values["sex"] and years >= row[1]][-1]
    return Decimal(slope) * _w(values) + Decimal(intercept)


# IOM 2005 EER for adults (19+): the physical activity coefficient by sex and level.
EER_PA = {
    "male": {"sedentary": "1.00", "low_active": "1.11", "active": "1.25", "very_active": "1.48"},
    "female": {"sedentary": "1.00", "low_active": "1.12", "active": "1.27", "very_active": "1.45"},
}


def _eer(values: Mapping[str, Any]) -> Decimal:
    pa = Decimal(EER_PA[values["sex"]][values["pa_level"]])
    meters = _h(values) / Decimal(100)
    if values["sex"] == "male":
        return (
            Decimal(662)
            - Decimal("9.53") * _years(values)
            + pa * (Decimal("15.91") * _w(values) + Decimal("539.6") * meters)
        )
    return Decimal(354) - Decimal("6.91") * _years(values) + pa * (Decimal("9.36") * _w(values) + Decimal(726) * meters)


def _eer_applies(values: Mapping[str, Any]) -> str | None:
    reason = _base(values, "weight_kg", "height_cm", "pa_level")
    if reason:
        return reason
    if int(values["age_months"]) < 19 * 12:
        return str(_("Equação de adultos do IOM (a partir de 19 anos)."))
    if values["pa_level"] not in EER_PA["male"]:
        return str(_("Nível de atividade desconhecido."))
    return None


BMR_FORMULAS = (
    register(
        FormulaSpec(
            "bmr.harris_benedict_1919",
            1,
            "bmr",
            _("Harris-Benedict (1919)"),
            "Harris JA, Benedict FG. A biometric study of human basal metabolism. Proc Natl Acad Sci USA 1918;4:370-3; "
            "Carnegie Institution of Washington, Publication 279, 1919.",
            ("sex", "age_months", "weight_kg", "height_cm"),
            lambda v: _base(v, "weight_kg", "height_cm"),
            _hb1919,
        )
    ),
    register(
        FormulaSpec(
            "bmr.harris_benedict_1984",
            1,
            "bmr",
            _("Harris-Benedict revisada (Roza & Shizgal, 1984)"),
            "Roza AM, Shizgal HM. The Harris Benedict equation reevaluated: resting energy requirements and the body cell "
            "mass. Am J Clin Nutr 1984;40:168-82.",
            ("sex", "age_months", "weight_kg", "height_cm"),
            lambda v: _base(v, "weight_kg", "height_cm"),
            _hb1984,
        )
    ),
    register(
        FormulaSpec(
            "bmr.mifflin_st_jeor",
            1,
            "bmr",
            _("Mifflin-St Jeor (1990)"),
            "Mifflin MD, St Jeor ST, Hill LA, Scott BJ, Daugherty SA, Koh YO. A new predictive equation for resting "
            "energy expenditure in healthy individuals. Am J Clin Nutr 1990;51:241-7.",
            ("sex", "age_months", "weight_kg", "height_cm"),
            lambda v: _base(v, "weight_kg", "height_cm"),
            _mifflin,
        )
    ),
    register(
        FormulaSpec(
            "bmr.cunningham",
            1,
            "bmr",
            _("Cunningham (1980), pela massa magra"),
            "Cunningham JJ. A reanalysis of the factors influencing basal metabolic rate in normal adults. Am J Clin "
            "Nutr 1980;33:2372-4.",
            ("sex", "age_months", "lean_mass_kg"),
            lambda v: _base(v, "lean_mass_kg"),
            _cunningham,
        )
    ),
    register(
        FormulaSpec(
            "bmr.katch_mcardle",
            1,
            "bmr",
            _("Katch-McArdle, pela massa magra"),
            "McArdle WD, Katch FI, Katch VL. Exercise Physiology: Energy, Nutrition, and Human Performance.",
            ("sex", "age_months", "lean_mass_kg"),
            lambda v: _base(v, "lean_mass_kg"),
            _katch,
        )
    ),
    register(
        FormulaSpec(
            "bmr.fao_who_2001",
            1,
            "bmr",
            _("FAO/OMS/UNU (2001), pelo peso e faixa etária"),
            "FAO/WHO/UNU. Human energy requirements. Report of a Joint FAO/WHO/UNU Expert Consultation, Rome, 17-24 "
            "October 2001. FAO Food and Nutrition Technical Report Series 1, 2004.",
            ("sex", "age_months", "weight_kg"),
            lambda v: _base(v, "weight_kg", adult=False),
            _fao,
            constants=FAO_TABLE,
        )
    ),
    register(
        FormulaSpec(
            "bmr.iom_eer_2005",
            1,
            "bmr",
            _("IOM (2005), necessidade estimada de energia (EER)"),
            "Institute of Medicine. Dietary Reference Intakes for Energy, Carbohydrate, Fiber, Fat, Fatty Acids, "
            "Cholesterol, Protein, and Amino Acids. Washington: National Academies Press, 2005.",
            ("sex", "age_months", "weight_kg", "height_cm", "pa_level"),
            _eer_applies,
            _eer,
            constants=tuple(
                sorted((sex, level, value) for sex, levels in EER_PA.items() for level, value in levels.items())
            ),
        )
    ),
)
# The EER already includes the activity: with it the activity factor is 1.
INCLUDES_ACTIVITY = {"bmr.iom_eer_2005"}


def _met(values: Mapping[str, Any]) -> Decimal:
    """kcal per day of one activity: MET × weight (kg) × hours per session × sessions per week ÷ 7."""
    met = decimal(values["met"], "met")
    hours = decimal(values["minutes"], "minutes") / Decimal(60)
    return met * _w(values) * hours * decimal(values["days_per_week"], "days_per_week") / Decimal(7)


MET = register(
    FormulaSpec(
        "activity.met",
        1,
        "activity",
        _("Gasto da atividade em METs"),
        "Ainsworth BE et al. 2011 Compendium of Physical Activities: a second update of codes and MET values. Med Sci "
        "Sports Exerc 2011;43:1575-81.",
        ("met", "minutes", "days_per_week", "weight_kg"),
        lambda v: (
            None
            if all(v.get(name) not in (None, "") for name in ("met", "minutes", "days_per_week", "weight_kg"))
            else str(_("Falta a atividade ou o peso."))
        ),
        _met,
    )
)


def _tee(values: Mapping[str, Any]) -> Decimal:
    return (
        decimal(values["bmr_kcal"], "bmr_kcal") * decimal(values["activity_factor"], "activity_factor")
        + decimal(values["activities_kcal"], "activities_kcal")
        + decimal(values["adjustments_kcal"], "adjustments_kcal")
    )


TEE = register(
    FormulaSpec(
        "tee.sum",
        1,
        "tee",
        _("Gasto energético total (soma das parcelas)"),
        "GET = TMB × fator de atividade + atividades em METs + ajustes clínicos (regra RN-03 do documento de requisitos).",
        ("bmr_kcal", "activity_factor", "activities_kcal", "adjustments_kcal"),
        lambda v: None,
        _tee,
        checked=True,  # an arithmetic rule of the product, not a published equation
    )
)


@dataclass(frozen=True, slots=True)
class Activity:
    code: str
    label: str
    met: Decimal
    edition: str


@lru_cache(maxsize=1)
def mets_catalog() -> tuple[Activity, ...]:
    """The activities of the METs file, read once per process like the other reference files."""
    lines = METS_FILE.read_text(encoding="utf-8").splitlines()
    return tuple(
        Activity(*cells[:2], Decimal(cells[2]), cells[3]) for cells in (line.split(";") for line in lines[1:] if line)
    )


@dataclass(frozen=True, slots=True)
class EnergyBreakdown:
    """RN-03: the four parts, rounded only here (kcal as integers)."""

    bmr_kcal: Decimal
    activity_factor: Decimal
    bmr_with_activity_kcal: Decimal
    activities_kcal: Decimal
    adjustments_kcal: Decimal
    tee_kcal: Decimal


def breakdown(
    *,
    bmr: Decimal,
    activity_factor: Decimal,
    weight_kg: Decimal | None,
    activities: Sequence[tuple[Decimal, Decimal, Decimal]],
    adjustments: Sequence[Decimal],
) -> EnergyBreakdown:
    """Activities are ``(met, minutes, days_per_week)``; adjustments are kcal per day (positive or negative)."""
    with localcontext(CONTEXT):
        activity_kcal = Decimal(0)
        for met, minutes, days in activities:
            if weight_kg is None:
                raise FormulaError(str(_("As atividades em METs precisam do peso.")))
            activity_kcal += MET.evaluate(
                {"met": met, "minutes": minutes, "days_per_week": days, "weight_kg": weight_kg}
            )
        adjustments_kcal = sum((Decimal(item) for item in adjustments), Decimal(0))
        tee = TEE.evaluate(
            {
                "bmr_kcal": bmr,
                "activity_factor": activity_factor,
                "activities_kcal": activity_kcal,
                "adjustments_kcal": adjustments_kcal,
            }
        )
    whole = Decimal(1)
    return EnergyBreakdown(
        bmr.quantize(whole),
        activity_factor,
        (bmr * activity_factor).quantize(whole),
        activity_kcal.quantize(whole),
        adjustments_kcal.quantize(whole),
        tee.quantize(whole),
    )
