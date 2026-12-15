"""The registry of nutrients: code, unit, label and output decimals (plan, section 8.1).

Every nutrient vector of the app (global foods, the clinic's own foods, snapshots of other apps) uses
only these codes, with values per 100 g of edible portion. A code missing from a vector means
"unknown", never zero. Pure module: no ORM, no Django settings.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from django.utils.translation import gettext_lazy as _


@dataclass(frozen=True, slots=True)
class Nutrient:
    code: str
    unit: str
    label: object
    decimals: int


NUTRIENTS: tuple[Nutrient, ...] = (
    Nutrient("energy_kcal", "kcal", _("Energia"), 0),
    Nutrient("protein_g", "g", _("Proteínas"), 1),
    Nutrient("carbohydrate_g", "g", _("Carboidratos"), 1),
    Nutrient("lipid_g", "g", _("Lipídios"), 1),
    Nutrient("fiber_g", "g", _("Fibra alimentar"), 1),
    Nutrient("saturated_g", "g", _("Gorduras saturadas"), 1),
    Nutrient("monounsaturated_g", "g", _("Gorduras monoinsaturadas"), 1),
    Nutrient("polyunsaturated_g", "g", _("Gorduras poli-insaturadas"), 1),
    Nutrient("trans_g", "g", _("Gorduras trans"), 1),
    Nutrient("cholesterol_mg", "mg", _("Colesterol"), 0),
    Nutrient("calcium_mg", "mg", _("Cálcio"), 0),
    Nutrient("iron_mg", "mg", _("Ferro"), 1),
    Nutrient("magnesium_mg", "mg", _("Magnésio"), 0),
    Nutrient("phosphorus_mg", "mg", _("Fósforo"), 0),
    Nutrient("potassium_mg", "mg", _("Potássio"), 0),
    Nutrient("sodium_mg", "mg", _("Sódio"), 0),
    Nutrient("zinc_mg", "mg", _("Zinco"), 1),
    Nutrient("copper_mg", "mg", _("Cobre"), 2),
    Nutrient("manganese_mg", "mg", _("Manganês"), 2),
    Nutrient("selenium_mcg", "mcg", _("Selênio"), 1),
    Nutrient("vitamin_a_rae_mcg", "mcg", _("Vitamina A (RAE)"), 0),
    Nutrient("thiamin_mg", "mg", _("Tiamina"), 2),
    Nutrient("riboflavin_mg", "mg", _("Riboflavina"), 2),
    Nutrient("niacin_mg", "mg", _("Niacina"), 1),
    Nutrient("pyridoxine_mg", "mg", _("Piridoxina"), 2),
    Nutrient("folate_dfe_mcg", "mcg", _("Folato (DFE)"), 0),
    Nutrient("cobalamin_mcg", "mcg", _("Vitamina B12"), 1),
    Nutrient("vitamin_c_mg", "mg", _("Vitamina C"), 1),
    Nutrient("vitamin_d_mcg", "mcg", _("Vitamina D"), 1),
    Nutrient("vitamin_e_mg", "mg", _("Vitamina E"), 1),
    Nutrient("added_sugar_g", "g", _("Açúcares adicionados"), 1),
    Nutrient("total_sugar_g", "g", _("Açúcares totais"), 1),
)
BY_CODE: dict[str, Nutrient] = {item.code: item for item in NUTRIENTS}
CODES: tuple[str, ...] = tuple(BY_CODE)
# The four values every plan and survey shows first.
MACROS = ("energy_kcal", "protein_g", "carbohydrate_g", "lipid_g")
# Upper bound of a value per 100 g, against typing errors: about 100 g per 100 g and 900 kcal (pure
# fat), with the margin of the rounding of compiled tables (POF 2008-2009: olive oil with 100.43 g of
# lipids, lard with 902 kcal).
_MAXIMUM = {"g": Decimal(101), "kcal": Decimal(910), "mg": Decimal(100000), "mcg": Decimal(10000000)}


class NutrientError(ValueError):
    """A nutrient vector that cannot be stored: unknown code, negative or malformed value."""

    def __init__(self, code: str, reason: str) -> None:
        super().__init__(f"{code}: {reason}")
        self.code = code
        self.reason = reason


def get(code: str) -> Nutrient:
    try:
        return BY_CODE[code]
    except KeyError:
        raise NutrientError(code, "unknown") from None


def to_decimal(value: object) -> Decimal:
    """A finite, non-negative ``Decimal`` from a ``Decimal``, an ``int`` or a decimal text (comma or dot)."""
    if isinstance(value, bool) or isinstance(value, float):
        raise InvalidOperation("use Decimal, int or text")
    if isinstance(value, Decimal):
        number = value
    elif isinstance(value, int):
        number = Decimal(value)
    elif isinstance(value, str):
        number = Decimal(value.strip().replace(",", "."))
    else:
        raise InvalidOperation("unsupported type")
    if not number.is_finite():
        raise InvalidOperation("not finite")
    return number


def clean_vector(values: object) -> dict[str, str]:
    """The storable form of a vector per 100 g: ``{code: canonical decimal text}``, only known codes.

    ``None`` values are dropped (unknown). Raises ``NutrientError`` for an unknown code, a value that
    is not a decimal number, a negative value or one above the physical maximum of its unit.
    """
    if values is None:
        return {}
    items = values.items() if isinstance(values, dict) else values
    clean: dict[str, str] = {}
    for code, raw in items:
        nutrient = get(code)
        if raw is None or raw == "":
            continue
        try:
            number = to_decimal(raw)
        except (InvalidOperation, ValueError):
            raise NutrientError(code, "not_a_number") from None
        if number < 0:
            raise NutrientError(code, "negative")
        if number > _MAXIMUM[nutrient.unit]:
            raise NutrientError(code, "too_large")
        if code in clean:
            raise NutrientError(code, "repeated")
        clean[code] = canonical(number)
    return clean


def canonical(number: Decimal) -> str:
    """Decimal text without exponent and without trailing zeros (``12.50`` -> ``12.5``, ``0E-3`` -> ``0``)."""
    normalized = number.normalize()
    if normalized == 0:
        return "0"
    text = format(normalized, "f")
    return text


def read_vector(stored: dict[str, str] | None) -> dict[str, Decimal]:
    """The stored vector as ``Decimal`` values; codes no longer registered are ignored."""
    return {code: Decimal(value) for code, value in (stored or {}).items() if code in BY_CODE}
