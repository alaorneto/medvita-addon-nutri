"""Parser of the package's list of what a nutritionist may use (``refdata/scope_catalog_v1.csv``); no ORM.

UTF-8, separated by ``;``, header ``kind;code;label;group;reference``. The whole file is read before
anything is written; the first problem raises ``CatalogError`` with the line number (1 = header).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .models import ScopeKind

COLUMNS = ("kind", "code", "label", "group", "reference")
_CODE = re.compile(r"^[a-z0-9][a-z0-9_]{0,59}$")
_VERSION = re.compile(r"^[a-z0-9][a-z0-9.-]{0,19}$")


class CatalogError(ValueError):
    def __init__(self, line: int, message: str) -> None:
        super().__init__(f"line {line}: {message}" if line else message)
        self.line = line


@dataclass(frozen=True, slots=True)
class ScopeRow:
    kind: str
    code: str
    label: str
    group: str
    reference: str


def check_version(value: str) -> str:
    if not isinstance(value, str) or not _VERSION.match(value):
        raise CatalogError(0, "Use a version of lower case letters, digits, dots and hyphens (up to 20).")
    return value


def read_scope_catalog(lines: list[str]) -> tuple[ScopeRow, ...]:
    if not lines:
        raise CatalogError(1, "the file is empty")
    if tuple(cell.strip() for cell in lines[0].split(";")) != COLUMNS:
        raise CatalogError(1, f"the header must be {';'.join(COLUMNS)}")
    seen: set[tuple[str, str]] = set()
    rows = []
    for number, line in enumerate(lines[1:], start=2):
        if not line.strip():
            continue
        cells = [cell.strip() for cell in line.split(";")]
        if len(cells) != len(COLUMNS):
            raise CatalogError(number, f"expected {len(COLUMNS)} columns, found {len(cells)}")
        kind, code, label, group, reference = cells
        if kind not in ScopeKind.values:
            raise CatalogError(number, f"unknown kind {kind}")
        if not _CODE.match(code):
            raise CatalogError(number, "invalid code")
        if (kind, code) in seen:
            raise CatalogError(number, f"repeated {kind} {code}")
        seen.add((kind, code))
        if not label or len(label) > 200 or len(group) > 120 or len(reference) > 300:
            raise CatalogError(number, "label (1 to 200), group (up to 120) or reference (up to 300) out of size")
        rows.append(ScopeRow(kind, code, label, group, reference))
    if not rows:
        raise CatalogError(2, "no rows")
    return tuple(rows)
