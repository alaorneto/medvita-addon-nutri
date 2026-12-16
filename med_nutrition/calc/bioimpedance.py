"""The canonical CSV of bioimpedance (RF-12, #94; ADR-006 in ``docs/adr.md``): reading and range checks, pure.

One measurement per line, with a header. The separator is ``,`` or ``;`` (from the header); with ``;`` the
decimal comma is accepted. Columns, in any order (an unknown column is refused, so a typo never drops a value
silently):

========================  ============================================  ==========
column                    value                                         required
========================  ============================================  ==========
``data``                  date of the measurement, ``AAAA-MM-DD``       yes
``gordura_pct``           body fat, %                                   yes
``peso_kg``               weight on the device, kg                      no
``massa_gorda_kg``        fat mass, kg                                  no
``massa_magra_kg``        fat-free mass, kg                             no
``agua_pct``              total body water, % of the weight             no
``gordura_visceral``      visceral fat level of the device              no
``aparelho``              device (maker and model), free text           no
========================  ============================================  ==========

The ranges only catch a typing or export error; they are not clinical limits. A line that fails is reported
by its number and its column, never by its values: the report goes to the screen and never carries a value of
health. With the weight and the fat percentage, a missing fat mass or fat-free mass is derived by the
definition (fat mass = weight × fat % ÷ 100; fat-free = weight − fat mass), and the derived names are kept.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation, localcontext

from .registry import CONTEXT

MAX_BYTES = 256 * 1024
MAX_LINES = 500
REQUIRED = ("data", "gordura_pct")
NUMBERS = {
    "gordura_pct": (Decimal("2"), Decimal("75")),
    "peso_kg": (Decimal("2"), Decimal("400")),
    "massa_gorda_kg": (Decimal("0.1"), Decimal("300")),
    "massa_magra_kg": (Decimal("1"), Decimal("300")),
    "agua_pct": (Decimal("20"), Decimal("85")),
    "gordura_visceral": (Decimal("1"), Decimal("60")),
}
COLUMNS = ("data", *NUMBERS, "aparelho")
ONE_DECIMAL = Decimal("0.1")
HUNDRED = Decimal(100)


class BioimpedanceFileError(ValueError):
    """The file as a whole is refused: ``code`` is ``empty``, ``too_large``, ``encoding``, ``header``,
    ``missing_column``, ``unknown_column`` or ``too_many_lines``; ``column`` names the column when there is one."""

    def __init__(self, code: str, column: str = "") -> None:
        super().__init__(code)
        self.code = code
        self.column = column


@dataclass(frozen=True, slots=True)
class Measurement:
    line: int
    measured_on: date
    fat_percent: Decimal
    weight_kg: Decimal | None
    fat_mass_kg: Decimal | None
    lean_mass_kg: Decimal | None
    water_percent: Decimal | None
    visceral_fat: Decimal | None
    device: str
    derived: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Refusal:
    """A refused line: ``reason`` is ``required``, ``not_a_number``, ``out_of_range``, ``not_a_date``,
    ``future``, ``too_long``, ``columns`` (a line with more or fewer cells) or ``inconsistent`` (a mass above
    the weight)."""

    line: int
    column: str
    reason: str


@dataclass(frozen=True, slots=True)
class BioimpedanceFile:
    measurements: tuple[Measurement, ...]
    refused: tuple[Refusal, ...]


def _number(text: str, decimal_comma: bool) -> Decimal:
    text = text.strip()
    if decimal_comma:
        text = text.replace(",", ".")
    try:
        value = Decimal(text)
    except InvalidOperation:
        raise ValueError("not_a_number") from None
    if not value.is_finite():
        raise ValueError("not_a_number")
    return value


def _one(value: Decimal) -> Decimal:
    return value.quantize(ONE_DECIMAL, rounding=ROUND_HALF_EVEN)


def read(content: bytes, *, today: date) -> BioimpedanceFile:
    """Read the canonical CSV; ``today`` bounds the dates (no measurement in the future)."""
    if not content or not content.strip():
        raise BioimpedanceFileError("empty")
    if len(content) > MAX_BYTES:
        raise BioimpedanceFileError("too_large")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise BioimpedanceFileError("encoding") from None
    first = text.splitlines()[0] if text.splitlines() else ""
    delimiter = ";" if first.count(";") > first.count(",") else ","
    rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    header = [cell.strip().lower() for cell in rows[0]] if rows else []
    if not header or len(set(header)) != len(header):
        raise BioimpedanceFileError("header")
    for name in header:
        if name not in COLUMNS:
            raise BioimpedanceFileError("unknown_column", name)
    for name in REQUIRED:
        if name not in header:
            raise BioimpedanceFileError("missing_column", name)
    body = [(number, row) for number, row in enumerate(rows[1:], start=2) if any(cell.strip() for cell in row)]
    if len(body) > MAX_LINES:
        raise BioimpedanceFileError("too_many_lines")
    measurements: list[Measurement] = []
    refused: list[Refusal] = []
    with localcontext(CONTEXT):
        for number, row in body:
            if len(row) != len(header):
                refused.append(Refusal(number, "", "columns"))
                continue
            cells = dict(zip(header, (cell.strip() for cell in row), strict=True))
            problem = _measurement(number, cells, delimiter == ";", today)
            if isinstance(problem, Refusal):
                refused.append(problem)
            else:
                measurements.append(problem)
    return BioimpedanceFile(tuple(measurements), tuple(refused))


def _measurement(number: int, cells: dict[str, str], decimal_comma: bool, today: date) -> Measurement | Refusal:
    for name in REQUIRED:
        if not cells.get(name):
            return Refusal(number, name, "required")
    try:
        measured_on = date.fromisoformat(cells["data"])
    except ValueError:
        return Refusal(number, "data", "not_a_date")
    if measured_on > today:
        return Refusal(number, "data", "future")
    values: dict[str, Decimal | None] = {}
    for name, (low, high) in NUMBERS.items():
        text = cells.get(name, "")
        if not text:
            values[name] = None
            continue
        try:
            value = _number(text, decimal_comma)
        except ValueError:
            return Refusal(number, name, "not_a_number")
        if not low <= value <= high:
            return Refusal(number, name, "out_of_range")
        values[name] = value
    device = cells.get("aparelho", "")
    if len(device) > 80:
        return Refusal(number, "aparelho", "too_long")
    weight, fat = values["peso_kg"], values["gordura_pct"]
    fat_mass, lean = values["massa_gorda_kg"], values["massa_magra_kg"]
    derived: list[str] = []
    if weight is not None:
        for name, mass in (("massa_gorda_kg", fat_mass), ("massa_magra_kg", lean)):
            if mass is not None and mass > weight:
                return Refusal(number, name, "inconsistent")
        if fat_mass is None:
            fat_mass = weight * fat / HUNDRED
            derived.append("massa_gorda_kg")
        if lean is None:
            lean = weight - fat_mass
            derived.append("massa_magra_kg")
    if fat is None:  # required above; kept for the type checker
        return Refusal(number, "gordura_pct", "required")
    return Measurement(
        number,
        measured_on,
        _one(fat),
        weight,
        _one(fat_mass) if fat_mass is not None else None,
        _one(lean) if lean is not None else None,
        values["agua_pct"],
        values["gordura_visceral"],
        device,
        tuple(derived),
    )


def pick(measurements: tuple[Measurement, ...], *, assessed_on: date, window_days: int = 7) -> Measurement | None:
    """The measurement that goes into the assessment: the latest dated from ``window_days`` before the
    assessment's date to that date; the last line wins a tie. ``None`` when no line is in the window."""
    inside = [item for item in measurements if 0 <= (assessed_on - item.measured_on).days <= window_days]
    if not inside:
        return None
    return max(inside, key=lambda item: (item.measured_on, item.line))
