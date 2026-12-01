"""The registry of versioned formulas (RN-06; plan, section 9.1). Pure: no ORM, no Django, no clock.

Every formula is a ``FormulaSpec(code, version, ...)``. A published version never changes: a fix is a
new version, and the stored results keep the code and version they were computed with. The
fingerprint of each published version (the source of ``compute`` plus ``constants``) is frozen in
``tests/formula_fingerprints.json``; changing it fails ``tests/unit/test_formula_fingerprints.py``.

``checked`` says whether the coefficients were checked against the primary publication. Until the
G1 gate, the formulas come from the secondary literature (decision of 2026-12-01) and are ``False``;
the screens and documents show it.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from decimal import ROUND_HALF_EVEN, Context, Decimal, InvalidOperation, localcontext
from typing import Any

CONTEXT = Context(prec=28, rounding=ROUND_HALF_EVEN)


class FormulaError(ValueError):
    """A formula that cannot be computed with the inputs (missing, out of range): the reason is user-facing."""


@dataclass(frozen=True)
class FormulaSpec:
    code: str
    version: int
    kind: str
    label: Any
    citation: str
    inputs: tuple[str, ...]
    applies: Callable[[Mapping[str, Any]], str | None]
    compute: Callable[[Mapping[str, Any]], Decimal]
    constants: tuple = field(default=())
    checked: bool = False

    def evaluate(self, values: Mapping[str, Any]) -> Decimal:
        reason = self.applies(values)
        if reason:
            raise FormulaError(reason)
        with localcontext(CONTEXT):
            return self.compute(values)


_REGISTRY: dict[tuple[str, int], FormulaSpec] = {}


def register(spec: FormulaSpec) -> FormulaSpec:
    """Add a formula version; a repeated ``(code, version)`` is refused."""
    key = (spec.code, spec.version)
    if key in _REGISTRY:
        raise ValueError(f"Formula {spec.code} v{spec.version} is already registered: publish a new version.")
    if type(spec.version) is not int or spec.version < 1:
        raise ValueError("A formula version is a positive integer.")
    _REGISTRY[key] = spec
    return spec


def get(code: str, version: int | None = None) -> FormulaSpec:
    """A version of a formula, the newest when ``version`` is ``None``; ``KeyError`` when unknown."""
    if version is not None:
        return _REGISTRY[(code, version)]
    versions = [spec for (name, _number), spec in _REGISTRY.items() if name == code]
    if not versions:
        raise KeyError(code)
    return max(versions, key=lambda spec: spec.version)


def all_specs() -> tuple[FormulaSpec, ...]:
    return tuple(sorted(_REGISTRY.values(), key=lambda spec: (spec.code, spec.version)))


@dataclass(frozen=True, slots=True)
class Availability:
    spec: FormulaSpec
    reason: str | None

    @property
    def available(self) -> bool:
        return self.reason is None


def available(kind: str, values: Mapping[str, Any]) -> tuple[Availability, ...]:
    """The newest version of each formula of ``kind``, with ``reason`` set when it does not apply to ``values``."""
    newest: dict[str, FormulaSpec] = {}
    for spec in _REGISTRY.values():
        if spec.kind == kind and (spec.code not in newest or spec.version > newest[spec.code].version):
            newest[spec.code] = spec
    return tuple(
        Availability(spec, spec.applies(values)) for spec in sorted(newest.values(), key=lambda item: item.code)
    )


def fingerprint(spec: FormulaSpec) -> str:
    """SHA-256 of the source of ``compute`` and of ``constants``: what a published version freezes."""
    import hashlib
    import inspect

    text = inspect.getsource(spec.compute) + repr(spec.constants)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def decimal(value: Any, field_name: str) -> Decimal:
    """A finite ``Decimal`` from a value of the inputs; ``FormulaError`` naming the field otherwise."""
    if value is None or value == "" or isinstance(value, float | bool):
        raise FormulaError(field_name)
    try:
        number = Decimal(str(value).replace(",", "."))
    except InvalidOperation:
        raise FormulaError(field_name) from None
    if not number.is_finite():
        raise FormulaError(field_name)
    return number
