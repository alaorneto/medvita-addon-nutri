"""Model work of the supplement prescriptions: items, the dose alerts, the seal payload and the canonical text.

Called by ``service_api.py``, which authorizes first through ``policies.py``; nothing here checks
permissions.
"""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

from .calc.supplements import dose_alerts, ingredients
from .models import PrescriptionItem, SupplementPrescription


def items_of(row: SupplementPrescription) -> list[PrescriptionItem]:
    return list(PrescriptionItem.objects.filter(prescription=row).order_by("position", "sysid"))


def formula(item: PrescriptionItem) -> tuple[tuple[str, Decimal, str], ...]:
    return tuple((entry["code"], Decimal(entry["amount"]), entry["unit"]) for entry in item.formula)


def alerts(
    row: SupplementPrescription, items: list[PrescriptionItem] | None = None, *, catalog: Any = None
) -> tuple[Any, ...]:
    """The dose alerts of the prescription, against ``catalog`` (the package's ingredients and the organization's)."""
    items = items if items is not None else items_of(row)
    return dose_alerts(
        ((str(item.pk), formula(item), item.quantity, item.times_per_day) for item in items),
        age_months=row.age_months,
        catalog=catalog,
    )


def seal_payload(row: SupplementPrescription) -> dict[str, Any]:
    return {
        "chart": str(row.chart_id),
        "patient": str(row.patient_id),
        "author": str(row.author_id),
        "items": [
            (
                item.position,
                item.category,
                item.kind,
                item.product_ref,
                item.display_name,
                json.dumps(item.formula, sort_keys=True),
                str(item.quantity),
                item.unit_label,
                item.times_per_day,
                item.duration_days,
                item.route,
                item.instructions,
            )
            for item in items_of(row)
        ],
    }


def _number(value: Decimal) -> str:
    return format(Decimal(value).normalize(), "f").replace(".", ",")


# Vitamin D is prescribed in either unit: 1 mcg of cholecalciferol is 40 IU. Only how a dose is written; the
# amounts, the limits and the alerts stay in the unit of the catalog.
IU_PER_MCG = {("vitamin_d3", "mcg"): 40}


def dose_text(code: str, amount: Decimal, unit: str) -> str:
    """How an amount is written wherever it appears: ``25 mcg (1.000 UI)`` for vitamin D, ``5 g`` for the others."""
    text = f"{_number(amount)} {unit}"
    factor = IU_PER_MCG.get((code, unit))
    if factor is None:
        return text
    whole = f"{(Decimal(amount) * factor).quantize(Decimal(1)):,}".replace(",", ".")
    return f"{text} ({whole} UI)"


def prescription_text(row: SupplementPrescription, *, author_name: str, council_label: str, catalog: Any = None) -> str:
    """The canonical text of the prescription for the chart's document: the same items, the same text.

    It names the author's council and state (RN-09); never a date of the moment (the document has its own).
    """
    catalog = ingredients() if catalog is None else catalog
    lines = [f"Prescrição de suplementos {row.code}", ""]
    for number, item in enumerate(items_of(row), start=1):
        lines.append(f"{number}. {item.display_name}")
        for code, amount, unit in formula(item):
            name = catalog[code].name if code in catalog else code
            lines.append(f"   {name}: {dose_text(code, amount, unit)} por {item.unit_label}")
        times = "1 vez" if item.times_per_day == 1 else f"{item.times_per_day} vezes"
        posology = f"   Tomar {_number(item.quantity)} {item.unit_label}, {times} ao dia, via {item.route}"
        if item.duration_days:
            posology += f", por {item.duration_days} dias"
        lines.append(posology + ".")
        if item.instructions:
            lines.append(f"   {item.instructions}")
    if row.patient_guidance:
        lines.append("")
        lines.append("Orientações")
        lines.extend(row.patient_guidance.strip().splitlines())
    lines.append("")
    lines.append(f"{author_name} · {council_label}")
    return "\n".join(line.rstrip() for line in lines) + "\n"
