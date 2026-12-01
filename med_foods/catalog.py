"""Parsers of the canonical CSV files the load commands read (no ORM; docs/spec.md, "Carga das bases").

Every file is UTF-8, separated by ``;``, with a header line. The whole file is read before
anything is written: the first problem raises ``CatalogError`` with the line number (1 = header).
Decimal values accept a comma or a dot.

- Food table: ``source_code;name;group_code;edible_fraction;<nutrient code>...``. The first four
  columns are required and in this order; the nutrient columns are any of ``nutrients.CODES``. An
  empty cell is unknown.
- Household measures: ``source_code;label;grams``.
- Substitution groups: ``code;name;exchange_basis_kcal``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from .nutrients import CODES, NutrientError, clean_vector, to_decimal

FOOD_COLUMNS = ("source_code", "name", "group_code", "edible_fraction")
MEASURE_COLUMNS = ("source_code", "label", "grams")
GROUP_COLUMNS = ("code", "name", "exchange_basis_kcal")
_CODE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,39}$")
_VERSION = re.compile(r"^[a-z0-9][a-z0-9.-]{0,39}$")


class CatalogError(ValueError):
    def __init__(self, line: int, message: str) -> None:
        super().__init__(f"line {line}: {message}" if line else message)
        self.line = line


@dataclass(frozen=True, slots=True)
class FoodRow:
    source_code: str
    name: str
    group_code: str
    edible_fraction: Decimal | None
    nutrients: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class MeasureRow:
    source_code: str
    label: str
    grams: Decimal


@dataclass(frozen=True, slots=True)
class GroupRow:
    code: str
    name: str
    exchange_basis_kcal: Decimal


def check_version(value: str) -> str:
    """A version label: lower case letters, digits, dots and hyphens (``taco-4ed``, ``v1``)."""
    if not isinstance(value, str) or not _VERSION.match(value):
        raise CatalogError(0, "Use a version of lower case letters, digits, dots and hyphens (up to 40).")
    return value


def _rows(lines: list[str], header: tuple[str, ...], *, extra: tuple[str, ...] = ()) -> tuple[list[str], list]:
    if not lines:
        raise CatalogError(1, "the file is empty")
    columns = [cell.strip() for cell in lines[0].split(";")]
    if tuple(columns[: len(header)]) != header:
        raise CatalogError(1, f"the header must start with {';'.join(header)}")
    rest = columns[len(header) :]
    unknown = [name for name in rest if name not in extra]
    if unknown:
        raise CatalogError(1, f"unknown column {unknown[0]}")
    if len(set(rest)) != len(rest):
        raise CatalogError(1, "repeated column")
    body = []
    for number, line in enumerate(lines[1:], start=2):
        if not line.strip():
            continue
        cells = [cell.strip() for cell in line.split(";")]
        if len(cells) != len(columns):
            raise CatalogError(number, f"expected {len(columns)} columns, found {len(cells)}")
        body.append((number, cells))
    if not body:
        raise CatalogError(2, "no rows")
    return columns, body


def _code(value: str, number: int, field: str) -> str:
    if not _CODE.match(value):
        raise CatalogError(number, f"invalid {field}")
    return value


def _text(value: str, number: int, field: str, limit: int) -> str:
    clean = " ".join(value.split())
    if not clean or len(clean) > limit:
        raise CatalogError(number, f"{field} must have 1 to {limit} characters")
    return clean


def _decimal(value: str, number: int, field: str, *, positive: bool = True) -> Decimal:
    try:
        result = to_decimal(value)
    except (InvalidOperation, ValueError):
        raise CatalogError(number, f"{field} is not a number") from None
    if result < 0 or (positive and result == 0):
        raise CatalogError(number, f"{field} must be positive")
    return result


def read_food_table(lines: list[str]) -> tuple[FoodRow, ...]:
    columns, body = _rows(lines, FOOD_COLUMNS, extra=CODES)
    nutrient_columns = columns[len(FOOD_COLUMNS) :]
    seen: set[str] = set()
    rows = []
    for number, cells in body:
        code = _code(cells[0], number, "source_code")
        if code in seen:
            raise CatalogError(number, f"repeated source_code {code}")
        seen.add(code)
        group = cells[2]
        if group:
            _code(group, number, "group_code")
        fraction = None
        if cells[3]:
            fraction = _decimal(cells[3], number, "edible_fraction")
            if fraction > 1:
                raise CatalogError(number, "edible_fraction must be at most 1")
        try:
            vector = clean_vector(dict(zip(nutrient_columns, cells[len(FOOD_COLUMNS) :], strict=True)))
        except NutrientError as error:
            raise CatalogError(number, f"{error.code}: {error.reason}") from None
        rows.append(FoodRow(code, _text(cells[1], number, "name", 300), group, fraction, tuple(sorted(vector.items()))))
    return tuple(rows)


def read_measures(lines: list[str]) -> tuple[MeasureRow, ...]:
    _columns, body = _rows(lines, MEASURE_COLUMNS)
    seen: set[tuple[str, str]] = set()
    rows = []
    for number, cells in body:
        code = _code(cells[0], number, "source_code")
        label = _text(cells[1], number, "label", 120)
        if (code, label) in seen:
            raise CatalogError(number, f"repeated measure {label} of {code}")
        seen.add((code, label))
        grams = _decimal(cells[2], number, "grams")
        if grams.as_tuple().exponent < -3:
            raise CatalogError(number, "grams has more than three decimals")
        rows.append(MeasureRow(code, label, grams))
    return tuple(rows)


def read_groups(lines: list[str]) -> tuple[GroupRow, ...]:
    _columns, body = _rows(lines, GROUP_COLUMNS)
    seen: set[str] = set()
    rows = []
    for number, cells in body:
        code = _code(cells[0], number, "code")
        if code in seen:
            raise CatalogError(number, f"repeated code {code}")
        seen.add(code)
        basis = _decimal(cells[2], number, "exchange_basis_kcal")
        rows.append(GroupRow(code, _text(cells[1], number, "name", 120), basis))
    return tuple(rows)


def read_file(path) -> list[str]:
    """The lines of a UTF-8 file (with or without BOM); ``CatalogError`` for another encoding."""
    try:
        return path.read_text(encoding="utf-8-sig").splitlines()
    except UnicodeDecodeError:
        raise CatalogError(0, "Use a UTF-8 file.") from None
