"""Model work of the food app: validation of the clinic's foods and the search queries.

Called only by ``service_api.py``, which authorizes first; nothing here checks permissions.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from django.utils.translation import gettext

from skeleton.service_api import InvalidInput

from .compute import fold
from .models import Food, FoodGroup, FoodSource, LabelSource
from .nutrients import NutrientError, clean_vector, to_decimal

SEARCH_LIMIT = 50
MAX_WORDS = 5

_NUTRIENT_MESSAGES = {
    "unknown": "Nutriente desconhecido.",
    "not_a_number": "Use um número.",
    "negative": "O valor não pode ser negativo.",
    "too_large": "Valor acima do possível por 100 g.",
    "repeated": "Nutriente repetido.",
}


def nutrient_vector(values: object, field: str = "nutrients") -> dict[str, str]:
    """``clean_vector`` with the error as ``InvalidInput`` on ``<field>.<code>``."""
    try:
        return clean_vector(values)
    except NutrientError as error:
        raise InvalidInput({f"{field}.{error.code}": [gettext(_NUTRIENT_MESSAGES[error.reason])]}) from None


def grams(value: object, field: str) -> Decimal:
    """A positive amount in grams, with at most three decimals and below one ton."""
    try:
        number = to_decimal(value)
    except (InvalidOperation, ValueError):
        raise InvalidInput({field: [gettext("Use um número.")]}) from None
    if number <= 0 or number >= Decimal(1000000) or number.as_tuple().exponent < -3:
        raise InvalidInput({field: [gettext("Use um valor positivo, com até três casas decimais.")]})
    return number


def text(value: object, field: str, *, limit: int, required: bool = False) -> str:
    if not isinstance(value, str) or len(value.strip()) > limit:
        raise InvalidInput({field: [gettext("Use até %(limit)s caracteres.") % {"limit": limit}]})
    clean = " ".join(value.split())
    if required and not clean:
        raise InvalidInput({field: [gettext("Campo obrigatório.")]})
    return clean


def group_code(value: object) -> str:
    code = text(value, "group_code", limit=40)
    if code and not FoodGroup.objects.filter(code=code, is_current=True).exists():
        raise InvalidInput({"group_code": [gettext("Grupo desconhecido.")]})
    return code


def clean_custom_food(data: Any) -> dict[str, Any]:
    """The model values of a clinic's food from a ``CustomFoodInput``."""
    name = text(data.name, "name", limit=200, required=True)
    brand = text(data.brand, "brand", limit=120)
    if data.label_source not in (LabelSource.LABEL, LabelSource.MANUAL):
        raise InvalidInput({"label_source": [gettext("Use 'label' ou 'manual'.")]})
    serving = None if data.serving_grams is None else grams(data.serving_grams, "serving_grams")
    if data.label_source == LabelSource.LABEL and serving is None:
        raise InvalidInput({"serving_grams": [gettext("Um rótulo precisa da porção em gramas ou mililitros.")]})
    vector = nutrient_vector(data.nutrients)
    if "energy_kcal" not in vector:
        raise InvalidInput({"nutrients.energy_kcal": [gettext("Informe a energia.")]})
    return {
        "name": name,
        "brand": brand,
        "group_code": group_code(data.group_code),
        "serving_grams": serving,
        "serving_label": text(data.serving_label, "serving_label", limit=120),
        "nutrients": vector,
        "label_source": data.label_source,
        "search_text": fold(f"{name} {brand}")[:320],
    }


def search_words(query: object) -> list[str]:
    if not isinstance(query, str) or len(query) > 100:
        raise InvalidInput({"query": [gettext("Use até 100 caracteres.")]})
    return fold(query).split()[:MAX_WORDS]


def matching(rows: Any, words: list[str], limit: int) -> list[Any]:
    """Rows whose searchable text starts with the words first, then those that contain every word.

    The prefix uses the ``varchar_pattern_ops`` index of ``search_text``; the containment is a scan
    bounded by ``limit`` (docs/adr.md, ADR-002).
    """
    if not words:
        return list(rows.order_by("search_text", "sysid")[:limit])
    phrase = " ".join(words)
    first = list(rows.filter(search_text__startswith=phrase).order_by("search_text", "sysid")[:limit])
    if len(first) >= limit:
        return first
    rest = rows.exclude(pk__in=[row.pk for row in first])
    for word in words:
        rest = rest.filter(search_text__contains=word)
    return first + list(rest.order_by("search_text", "sysid")[: limit - len(first)])


def current_sources(codes: tuple[str, ...] | None = None) -> list[FoodSource]:
    rows = FoodSource.objects.filter(is_current=True)
    if codes is not None:
        rows = rows.filter(code__in=codes)
    return list(rows.order_by("code"))


def global_foods(sources: list[FoodSource]) -> Any:
    return Food.objects.filter(source__in=sources).select_related("source")
