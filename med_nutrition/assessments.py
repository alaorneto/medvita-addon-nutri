"""Model work of the assessments: reading, computing and the seal payload. Called by ``service_api.py``,
which authorizes first through ``policies.py``; nothing here checks permissions."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from .calc import growth
from .calc.anthropometry import BMI, MEASURES, bmi_classification, round_bmi
from .calc.body_composition import compose
from .calc.registry import FormulaError
from .models import AnthropometricMeasure, Assessment, BodyCompositionResult, GrowthAssessment

REFERENCE_SWITCH_DAYS = growth.STANDARDS_LAST_DAY


def age_of(birth: date, at: date) -> tuple[int, int]:
    """Age in completed days and completed months between the birth and the assessment date."""
    days = (at - birth).days
    months = (at.year - birth.year) * 12 + at.month - birth.month - (1 if at.day < birth.day else 0)
    return max(days, 0), max(months, 0)


def measures_of(row: Assessment) -> dict[str, Decimal]:
    rows = AnthropometricMeasure.objects.filter(assessment=row)
    return {item.measure: item.value for item in rows}


def formula_values(row: Assessment, measures: dict[str, Decimal]) -> dict[str, Any]:
    return {**{code: str(value) for code, value in measures.items()}, "sex": row.sex, "age_months": row.age_months}


def compute(row: Assessment, protocols: tuple[str, ...], fat_formula: str = "fat.siri") -> list[tuple[str, str]]:
    """BMI and its class, the WHO indicators for the age and the chosen body composition protocols.

    Replaces the computed rows of the draft; returns ``(protocol, reason)`` for each chosen protocol
    that could not run (it is never computed with zero).
    """
    measures = measures_of(row)
    values = formula_values(row, measures)
    # A recomputation replaces the draft's computed results: the old rows are deleted logically, never
    # physically. An imported bioimpedance (#94) is not computed here, so it stays.
    for item in BodyCompositionResult.objects.filter(assessment=row, source=BodyCompositionResult.Source.CALCULATED):
        item.delete()
    for item in GrowthAssessment.objects.filter(assessment=row):
        item.delete()
    row.bmi = row.bmi_zscore = row.bmi_formula_version = None
    row.bmi_class = ""
    refused: list[tuple[str, str]] = []
    bmi = None
    if "weight_kg" in measures and "height_cm" in measures:
        bmi = BMI.evaluate(values)
        row.bmi, row.bmi_formula_version = round_bmi(bmi), BMI.version
        if row.sex in ("male", "female") or row.age_months >= 228:
            try:
                found = bmi_classification(age_months=row.age_months, sex=row.sex, bmi=bmi, age_days=row.age_days)
            except FormulaError:
                found = None
            if found is not None:
                row.bmi_class = found.code
                row.bmi_zscore = found.zscore.quantize(Decimal("0.01")) if found.zscore is not None else None
    if row.sex in ("male", "female"):
        for indicator in growth.indicators_for(row.age_months, height_cm=measures.get("height_cm")):
            _label, measure = growth.INDICATORS[indicator]
            value = bmi if measure == "bmi" else measures.get(measure)
            if value is None:
                continue
            length = measures.get("height_cm") if indicator in ("weight_for_length", "weight_for_height") else None
            try:
                z = growth.zscore(indicator, sex=row.sex, value=value, age_days=row.age_days, length_cm=length)
            except FormulaError:
                continue
            code, _class = growth.classify(indicator, z, age_months=row.age_months)
            GrowthAssessment(
                organization_id=row.organization_id,
                assessment=row,
                indicator=indicator,
                reference="who2006" if row.age_days <= REFERENCE_SWITCH_DAYS else "who2007",
                formula_version=growth.ZSCORE.version,
                value=Decimal(value).quantize(Decimal("0.01")),
                zscore=z.quantize(Decimal("0.01")),
                percentile=growth.percentile(z),
                classification=code,
            ).save()
    for protocol in protocols:
        try:
            result = compose(protocol, values, fat_formula=fat_formula)
        except (FormulaError, KeyError) as error:
            refused.append((protocol, str(error) or protocol))
            continue
        BodyCompositionResult(
            organization_id=row.organization_id,
            assessment=row,
            protocol_code=result.protocol_code,
            protocol_version=result.protocol_version,
            fat_formula=result.fat_formula,
            fat_formula_version=result.fat_formula_version,
            inputs={key: values[key] for key in sorted(values) if key in MEASURES or key in ("sex", "age_months")},
            body_density=result.body_density,
            fat_percent=result.fat_percent,
            fat_mass_kg=result.fat_mass_kg,
            lean_mass_kg=result.lean_mass_kg,
            checked=result.checked,
        ).save()
    return refused


def seal_payload(row: Assessment) -> dict[str, Any]:
    """What the seal covers besides the assessment's own seal fields: its measures and results."""
    return {
        "chart": str(row.chart_id),
        "patient": str(row.patient_id),
        "author": str(row.author_id),
        "measures": sorted(
            (item.measure, str(item.value)) for item in AnthropometricMeasure.objects.filter(assessment=row)
        ),
        "compositions": sorted(
            (item.protocol_code, item.protocol_version, item.fat_formula, str(item.fat_percent))
            for item in BodyCompositionResult.objects.filter(assessment=row)
        ),
        "growth": sorted(
            (item.indicator, item.formula_version, str(item.zscore), item.classification)
            for item in GrowthAssessment.objects.filter(assessment=row)
        ),
    }


def summary_data(row: Assessment) -> tuple[tuple[str, Any], ...]:
    """The values of the ``assessment_summary`` section of the chart, from the finalized assessment."""
    from .calc.anthropometry import ADULT_CLASSES

    measures = measures_of(row)
    labels = {code: str(label) for _low, code, label in ADULT_CLASSES}
    data: list[tuple[str, Any]] = []
    if "weight_kg" in measures:
        data.append(("weight_kg", str(measures["weight_kg"])))
    if "height_cm" in measures:
        data.append(("height_cm", str(measures["height_cm"])))
    if row.bmi is not None:
        data.append(("bmi", str(row.bmi)))
    if row.bmi_class:
        if row.bmi_zscore is not None:
            data.append(("bmi_class", growth.classify("bmi_for_age", row.bmi_zscore, age_months=row.age_months)[1]))
        else:
            data.append(("bmi_class", labels.get(row.bmi_class, row.bmi_class)))
    composition = BodyCompositionResult.objects.filter(assessment=row).order_by("protocol_code").first()
    if composition is not None:
        data.append(("fat_percent", str(composition.fat_percent)))
        data.append(("fat_protocol", composition.protocol_code))
    return tuple(data)
