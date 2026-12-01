"""Comparison of a daily intake with the Dietary Reference Intakes (RF-08).

The reference changes by sex, age and life stage (pregnancy, lactation): ``refdata/dri_v1.csv``.
The words never diagnose where the method does not allow it: below the EAR is a *probable
inadequacy*, between the EAR and the RDA asks for *attention*, above the UL is *above the limit*;
where there is only an AI the comparison says only whether the intake reached it. A nutrient whose
intake is unknown, or incomplete because some food lacked it, is never shown as a deficit (only an
incomplete total that already passes the UL is certainly above it).

The values come from secondary literature and are not checked against the original tables
(``CHECKED``): the check is a G1 item (``docs/testing-evidence.md``). Pure module.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal, localcontext
from functools import lru_cache
from pathlib import Path

from django.utils.translation import gettext_lazy as _

from .registry import CONTEXT

DRI_FILE = Path(__file__).resolve().parents[1] / "refdata" / "dri_v1.csv"
DRI_VERSION = "v1"
CHECKED = False
STAGES = ("", "pregnancy", "lactation")

INADEQUATE = "inadequate"
ATTENTION = "attention"
ADEQUATE = "adequate"
ABOVE_UL = "above_ul"
ABOVE_CDRR = "above_cdrr"
AI_REACHED = "ai_reached"
AI_BELOW = "ai_below"
INCOMPLETE = "incomplete"
NO_REFERENCE = "no_reference"
STATUS_LABELS = {
    INADEQUATE: _("Provável inadequação (abaixo da EAR)"),
    ATTENTION: _("Atenção (entre a EAR e a RDA)"),
    ADEQUATE: _("Dentro da recomendação"),
    ABOVE_UL: _("Acima do limite (UL)"),
    ABOVE_CDRR: _("Acima do recomendado para reduzir risco (CDRR)"),
    AI_REACHED: _("Atinge a ingestão adequada (AI)"),
    AI_BELOW: _("Abaixo da AI: não permite concluir inadequação"),
    INCOMPLETE: _("Sem dado suficiente: algum alimento não tem este nutriente"),
    NO_REFERENCE: _("Sem referência para este perfil"),
}
# Statuses the screen highlights as a deficit or an excess.
DEFICITS = frozenset({INADEQUATE, ATTENTION})
EXCESSES = frozenset({ABOVE_UL, ABOVE_CDRR})


@dataclass(frozen=True, slots=True)
class DriRow:
    nutrient: str
    sex: str
    age_from_months: int
    age_to_months: int
    stage: str
    ear: Decimal | None
    rda: Decimal | None
    ai: Decimal | None
    ul: Decimal | None
    cdrr: Decimal | None
    source: str


@dataclass(frozen=True, slots=True)
class Comparison:
    nutrient: str
    intake: Decimal | None
    reference: DriRow | None
    status: str
    # Intake as a percentage of the RDA (or of the AI), rounded to an integer; None without both.
    percent: int | None


def _number(text: str) -> Decimal | None:
    return Decimal(text) if text else None


@lru_cache(maxsize=1)
def table() -> tuple[DriRow, ...]:
    lines = DRI_FILE.read_text(encoding="utf-8").splitlines()
    rows = []
    for line in lines[1:]:
        if not line:
            continue
        nutrient, sex, low, high, stage, ear, rda, ai, ul, cdrr, source = line.split(";")
        rows.append(
            DriRow(
                nutrient,
                sex,
                int(low),
                int(high),
                stage,
                _number(ear),
                _number(rda),
                _number(ai),
                _number(ul),
                _number(cdrr),
                source,
            )
        )
    return tuple(rows)


def nutrients() -> tuple[str, ...]:
    """The nutrients with a reference, in the order of the file."""
    return tuple(dict.fromkeys(row.nutrient for row in table()))


@lru_cache(maxsize=1)
def _index() -> dict[tuple[str, str], tuple[DriRow, ...]]:
    found: dict[tuple[str, str], list[DriRow]] = {}
    for row in table():
        found.setdefault((row.nutrient, row.stage), []).append(row)
    return {key: tuple(rows) for key, rows in found.items()}


def reference(nutrient: str, *, sex: str, age_months: int, stage: str = "") -> DriRow | None:
    """The reference of the profile; ``None`` when the age, the sex or the stage has none (never a guess)."""
    if stage not in STAGES:
        raise ValueError(f"stage: {stage}")
    for row in _index().get((nutrient, stage), ()):
        if row.sex not in ("any", sex):
            continue
        if row.age_from_months <= age_months < row.age_to_months:
            return row
    return None


def _status(value: Decimal | None, row: DriRow | None, incomplete: bool) -> str:
    if row is None:
        return NO_REFERENCE
    if value is None:
        return INCOMPLETE
    if row.ul is not None and value > row.ul:
        return ABOVE_UL
    if row.cdrr is not None and value > row.cdrr:
        return ABOVE_CDRR
    if incomplete:
        return INCOMPLETE
    if row.ear is not None:
        if value < row.ear:
            return INADEQUATE
        if row.rda is not None and value < row.rda:
            return ATTENTION
        return ADEQUATE
    if row.ai is not None:
        return AI_REACHED if value >= row.ai else AI_BELOW
    return NO_REFERENCE


def compare(
    intakes: Mapping[str, Decimal],
    *,
    sex: str,
    age_months: int,
    stage: str = "",
    incomplete: Iterable[str] = (),
) -> tuple[Comparison, ...]:
    """Each nutrient with a reference against the daily intake; ``incomplete`` names the partial totals."""
    partial = frozenset(incomplete)
    found = []
    for nutrient in nutrients():
        row = reference(nutrient, sex=sex, age_months=age_months, stage=stage)
        value = intakes.get(nutrient)
        value = Decimal(value) if value is not None else None
        percent = None
        goal = row and (row.rda or row.ai)
        if value is not None and goal:
            with localcontext(CONTEXT):
                percent = int((value * 100 / goal).quantize(Decimal(1)))
        found.append(Comparison(nutrient, value, row, _status(value, row, nutrient in partial), percent))
    return tuple(found)
