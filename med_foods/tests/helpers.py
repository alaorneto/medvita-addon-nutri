"""Preparation shared by the tests of the food app: the library set up by the administrator."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from ..service_api import CustomFoodInput, FoodService


def setup_library(clinic: Any, side: Any | None = None, *, groups: tuple[str, ...] = ("professionals",)) -> Any:
    side = side or clinic.a
    with clinic.as_user(side.admin, side.organization) as admin:
        return FoodService().setup(
            actor=admin, member_group_ids=tuple(side.groups[key] for key in groups), idempotency_key="library"
        )


def food_input(name: str = "Pão integral da casa", **values: Any) -> CustomFoodInput:
    values.setdefault("nutrients", (("energy_kcal", Decimal("250")), ("protein_g", Decimal("9.4"))))
    return CustomFoodInput(name=name, **values)
