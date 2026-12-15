"""What a professional of the organization validates: formula versions, reference files, loaded tables (G1).

Decision of 2026-12-15: the formulas and the reference data are confirmed by a professional registered
in the organization; until then the screens and documents say "Não validado pela organização". Each
item has a fingerprint, so a validation is of that exact content: a new formula version, a file with
another SHA-256 or another loaded table version is a new item, not validated.

The catalog is derived from the code (the formula registry), from the files of the package
(``refdata/``) and from the food tables ``med_foods`` loaded (through its ``service_api``). No ORM here
besides the food service; the decisions are in ``ReferenceValidation`` and the rules in the service.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

from django.utils.translation import gettext_lazy as _

FORMULA = "formula"
REFDATA = "refdata"
FOOD_SOURCE = "food_source"

REFDATA_DIR = Path(__file__).resolve().parent / "refdata"


@dataclass(frozen=True, slots=True)
class ValidationItem:
    kind: str
    code: str
    version: str
    fingerprint: str
    label: str
    group: str
    citation: str

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.kind, self.code, self.version)


# The reference files of the package that a professional validates: code, version, the file (or the
# directory, whose SHA256SUMS stands for it), label and source. ``scope_catalog`` is not here: the
# organization's selection is already its decision.
REFERENCE_FILES = (
    ("dri", "v1", "dri_v1.csv", _("Ingestão dietética de referência (DRI)"), "IOM 1997-2011; NASEM 2019"),
    ("mets", "v1", "mets_v1.csv", _("Compêndio de atividades físicas (MET)"), "Ainsworth BE et al., 2011"),
    (
        "supplement_ingredients",
        "v1",
        "supplement_ingredients_v1.csv",
        _("Limite superior tolerável dos ingredientes (UL)"),
        "IOM 1997-2011",
    ),
    (
        "allergen_synonyms",
        "v1",
        "allergen_synonyms_v1.csv",
        _("Sinônimos de alérgenos alimentares"),
        "RDC Anvisa 26/2015",
    ),
    ("who_growth", "2006-2007", "who_growth/SHA256SUMS", _("Curvas de crescimento da OMS (LMS)"), "OMS 2006; 2007"),
)


@cache
def file_fingerprint(name: str) -> str:
    """SHA-256 of a file of ``refdata/`` (for the WHO curves, of their ``SHA256SUMS``, which names each table)."""
    return hashlib.sha256((REFDATA_DIR / name).read_bytes()).hexdigest()


@cache
def formula_items() -> tuple[ValidationItem, ...]:
    """Every registered formula version (fixed once the app is loaded: computed once per process)."""
    from .calc import registry

    groups = {
        "bmi": _("IMC"),
        "growth": _("Crescimento"),
        "bodycomp": _("Composição corporal"),
        "fat": _("Composição corporal"),
        "bmr": _("Gasto energético"),
        "activity": _("Gasto energético"),
        "tee": _("Gasto energético"),
        "pregnancy": _("Gestação"),
    }
    return tuple(
        ValidationItem(
            FORMULA,
            spec.code,
            str(spec.version),
            registry.fingerprint(spec),
            str(spec.label),
            str(groups.get(spec.code.split(".", 1)[0], _("Fórmulas"))),
            spec.citation,
        )
        for spec in registry.all_specs()
    )


def refdata_items() -> tuple[ValidationItem, ...]:
    return tuple(
        ValidationItem(
            REFDATA, code, version, file_fingerprint(name), str(label), str(_("Dados de referência")), source
        )
        for code, version, name, label, source in REFERENCE_FILES
    )


def food_items(*, actor: Any) -> tuple[ValidationItem, ...]:
    """The current loaded food tables and the substitution groups, through the food service.

    A loaded table version never changes (``med_foods``): its row id stands for its content. The groups
    of one catalog version are fingerprinted by their rows. Without a readable food library, nothing.
    """
    from applications.med_foods.service_api import FoodService
    from skeleton.service_api import NotFound

    service = FoodService()
    try:
        sources = service.sources(actor=actor)
        groups = service.groups(actor=actor)
    except NotFound:
        return ()
    section = str(_("Tabelas de alimentos"))
    items = [
        ValidationItem(FOOD_SOURCE, row.code, row.version, str(row.sysid), row.name, section, row.citation)
        for row in sources
    ]
    by_version: dict[str, list[Any]] = {}
    for row in groups:
        by_version.setdefault(row.catalog_version, []).append(row)
    for version, rows in sorted(by_version.items()):
        state = sorted((row.code, row.name, str(row.exchange_basis_kcal.normalize())) for row in rows)
        items.append(
            ValidationItem(
                FOOD_SOURCE,
                "food_groups",
                version,
                hashlib.sha256(repr(state).encode("utf-8")).hexdigest(),
                str(_("Grupos de substituição")),
                section,
                "Philippi ST et al., Rev Nutr 1999",
            )
        )
    return tuple(items)


def catalog(*, actor: Any) -> tuple[ValidationItem, ...]:
    return formula_items() + refdata_items() + food_items(actor=actor)
