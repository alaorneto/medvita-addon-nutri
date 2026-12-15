"""The targets of a training phase in grams and kilocalories (RF-34, #95): pure.

The professional types the targets per kilogram of body weight; this module only multiplies by the weight and
adds the energy of the macronutrients by the Atwater general factors already used by the plan (``meals.ATWATER``).
No sport coefficient comes from the package. Grams are rounded to the whole gram only here, for output.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal, localcontext

from .meals import ATWATER
from .registry import CONTEXT

MACROS = (("protein_g", "protein_g_per_kg"), ("carbohydrate_g", "carbohydrate_g_per_kg"), ("lipid_g", "lipid_g_per_kg"))
# Typing guards of the targets per kilogram and of the energy, not clinical limits.
PER_KG_MAXIMUM = {"protein_g_per_kg": Decimal(6), "carbohydrate_g_per_kg": Decimal(20), "lipid_g_per_kg": Decimal(6)}
KCAL_RANGE = (300, 10000)


@dataclass(frozen=True, slots=True)
class PhaseTargets:
    """The targets for a weight: grams per day of each macronutrient typed, their energy and the typed energy."""

    weight_kg: Decimal
    macros: tuple[tuple[str, int], ...]
    macro_kcal: int
    target_kcal: int | None


def phase_targets(
    weight_kg: Decimal,
    *,
    target_kcal: int | None = None,
    protein_g_per_kg: Decimal | None = None,
    carbohydrate_g_per_kg: Decimal | None = None,
    lipid_g_per_kg: Decimal | None = None,
) -> PhaseTargets:
    if weight_kg is None or weight_kg <= 0:
        raise ValueError("weight_kg")
    per_kg = {
        "protein_g_per_kg": protein_g_per_kg,
        "carbohydrate_g_per_kg": carbohydrate_g_per_kg,
        "lipid_g_per_kg": lipid_g_per_kg,
    }
    factors = dict(ATWATER)
    with localcontext(CONTEXT):
        macros: list[tuple[str, int]] = []
        energy = Decimal(0)
        for code, field in MACROS:
            value = per_kg[field]
            if value is None:
                continue
            grams = weight_kg * value
            macros.append((code, int(grams.to_integral_value(rounding=ROUND_HALF_EVEN))))
            energy += grams * factors[code]
    return PhaseTargets(weight_kg, tuple(macros), int(energy.to_integral_value(rounding=ROUND_HALF_EVEN)), target_kcal)
