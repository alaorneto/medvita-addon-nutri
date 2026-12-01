"""Body density and fat percentage by skinfold protocols (RF-10). Pure.

**The coefficients come from the secondary literature** (decision of 2026-12-01): each ``FormulaSpec``
is ``checked=False`` until the G1 gate, when a professional checks it against the primary publication
in the citation and records it in ``docs/testing-evidence.md``. A missing skinfold or an age outside
the protocol's sample makes the protocol unavailable with the reason; it is never computed with zero.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, localcontext
from typing import Any

from django.utils.translation import gettext_lazy as _

from .anthropometry import MEASURES
from .registry import FormulaError, FormulaSpec, decimal, register

JP3_MALE_SITES = ("skinfold_chest_mm", "skinfold_abdominal_mm", "skinfold_thigh_mm")
JP3_FEMALE_SITES = ("skinfold_triceps_mm", "skinfold_suprailiac_mm", "skinfold_thigh_mm")
JP7_SITES = (
    "skinfold_chest_mm",
    "skinfold_midaxillary_mm",
    "skinfold_triceps_mm",
    "skinfold_subscapular_mm",
    "skinfold_abdominal_mm",
    "skinfold_suprailiac_mm",
    "skinfold_thigh_mm",
)
DW_SITES = ("skinfold_biceps_mm", "skinfold_triceps_mm", "skinfold_subscapular_mm", "skinfold_suprailiac_mm")
FAULKNER_SITES = ("skinfold_triceps_mm", "skinfold_subscapular_mm", "skinfold_suprailiac_mm", "skinfold_abdominal_mm")
PETROSKI_MALE_SITES = ("skinfold_subscapular_mm", "skinfold_triceps_mm", "skinfold_suprailiac_mm", "skinfold_calf_mm")
PETROSKI_FEMALE_SITES = ("skinfold_midaxillary_mm", "skinfold_suprailiac_mm", "skinfold_thigh_mm", "skinfold_calf_mm")


def _sum(values: Mapping[str, Any], sites: tuple[str, ...]) -> Decimal:
    return sum((decimal(values[site], site) for site in sites), Decimal(0))


def _years(values: Mapping[str, Any]) -> Decimal:
    return Decimal(int(values["age_months"])) / Decimal(12)


def _applies(sites: tuple[str, ...], sex: str | None, low_years: int, high_years: int):
    def check(values: Mapping[str, Any]) -> str | None:
        if values.get("sex") not in ("male", "female"):
            return str(_("Sexo do paciente não informado."))
        if sex is not None and values.get("sex") != sex:
            return str(_("Protocolo de outro sexo."))
        if values.get("age_months") in (None, ""):
            return str(_("Falta a idade."))
        missing = [site for site in sites if values.get(site) in (None, "")]
        if missing:
            labels = ", ".join(str(MEASURES[site][0]) for site in missing)
            return str(_("Falta: %(fields)s.") % {"fields": labels})
        years = int(values["age_months"]) // 12
        if not low_years <= years <= high_years:
            return str(_("Validado de %(low)s a %(high)s anos.") % {"low": low_years, "high": high_years})
        return None

    return check


def _jp3_male(values: Mapping[str, Any]) -> Decimal:
    total = _sum(values, JP3_MALE_SITES)
    return (
        Decimal("1.10938")
        - Decimal("0.0008267") * total
        + Decimal("0.0000016") * total * total
        - Decimal("0.0002574") * _years(values)
    )


def _jp3_female(values: Mapping[str, Any]) -> Decimal:
    total = _sum(values, JP3_FEMALE_SITES)
    return (
        Decimal("1.0994921")
        - Decimal("0.0009929") * total
        + Decimal("0.0000023") * total * total
        - Decimal("0.0001392") * _years(values)
    )


def _jp7(values: Mapping[str, Any]) -> Decimal:
    total = _sum(values, JP7_SITES)
    if values.get("sex") == "male":
        return (
            Decimal("1.112")
            - Decimal("0.00043499") * total
            + Decimal("0.00000055") * total * total
            - Decimal("0.00028826") * _years(values)
        )
    return (
        Decimal("1.097")
        - Decimal("0.00046971") * total
        + Decimal("0.00000056") * total * total
        - Decimal("0.00012828") * _years(values)
    )


# Durnin & Womersley (1974), sum of four skinfolds: (sex, first year of the band, c, m), Db = c - m·log10(sum).
DW_TABLE = (
    ("male", 17, "1.1620", "0.0630"),
    ("male", 20, "1.1631", "0.0632"),
    ("male", 30, "1.1422", "0.0544"),
    ("male", 40, "1.1620", "0.0700"),
    ("male", 50, "1.1715", "0.0779"),
    ("female", 17, "1.1549", "0.0678"),
    ("female", 20, "1.1599", "0.0717"),
    ("female", 30, "1.1423", "0.0632"),
    ("female", 40, "1.1333", "0.0612"),
    ("female", 50, "1.1339", "0.0645"),
)


def _durnin_womersley(values: Mapping[str, Any]) -> Decimal:
    years = int(values["age_months"]) // 12
    band = [row for row in DW_TABLE if row[0] == values["sex"] and years >= row[1]][-1]
    c, m = Decimal(band[2]), Decimal(band[3])
    return c - m * _sum(values, DW_SITES).log10()


def _faulkner(values: Mapping[str, Any]) -> Decimal:
    """Faulkner (1968) gives the fat percentage directly."""
    return Decimal("0.153") * _sum(values, FAULKNER_SITES) + Decimal("5.783")


def _petroski_male(values: Mapping[str, Any]) -> Decimal:
    total = _sum(values, PETROSKI_MALE_SITES)
    return (
        Decimal("1.10726863")
        - Decimal("0.00081201") * total
        + Decimal("0.00000212") * total * total
        - Decimal("0.00041761") * _years(values)
    )


def _petroski_female(values: Mapping[str, Any]) -> Decimal:
    total = _sum(values, PETROSKI_FEMALE_SITES)
    return Decimal("1.1954713") - Decimal("0.07513507") * total.log10() - Decimal("0.00041072") * _years(values)


def _siri(values: Mapping[str, Any]) -> Decimal:
    return Decimal(495) / decimal(values["body_density"], "body_density") - Decimal(450)


def _brozek(values: Mapping[str, Any]) -> Decimal:
    return Decimal(457) / decimal(values["body_density"], "body_density") - Decimal("414.2")


def _density_applies(values: Mapping[str, Any]) -> str | None:
    if values.get("body_density") in (None, ""):
        return str(_("Falta a densidade corporal."))
    return None


# kind "density": the protocol gives the body density (g/ml); kind "fat_percent": it gives the % directly.
DENSITY_PROTOCOLS = (
    register(
        FormulaSpec(
            "bodycomp.jp3_male",
            1,
            "density",
            _("Jackson & Pollock, 3 dobras (homens)"),
            "Jackson AS, Pollock ML. Generalized equations for predicting body density of men. Br J Nutr 1978;40:497-504.",
            ("sex", "age_months", *JP3_MALE_SITES),
            _applies(JP3_MALE_SITES, "male", 18, 61),
            _jp3_male,
        )
    ),
    register(
        FormulaSpec(
            "bodycomp.jp3_female",
            1,
            "density",
            _("Jackson, Pollock & Ward, 3 dobras (mulheres)"),
            "Jackson AS, Pollock ML, Ward A. Generalized equations for predicting body density of women. Med Sci Sports "
            "Exerc 1980;12:175-81.",
            ("sex", "age_months", *JP3_FEMALE_SITES),
            _applies(JP3_FEMALE_SITES, "female", 18, 55),
            _jp3_female,
        )
    ),
    register(
        FormulaSpec(
            "bodycomp.jp7",
            1,
            "density",
            _("Jackson & Pollock, 7 dobras"),
            "Jackson AS, Pollock ML 1978 (homens); Jackson AS, Pollock ML, Ward A 1980 (mulheres).",
            ("sex", "age_months", *JP7_SITES),
            _applies(JP7_SITES, None, 18, 61),
            _jp7,
        )
    ),
    register(
        FormulaSpec(
            "bodycomp.durnin_womersley",
            1,
            "density",
            _("Durnin & Womersley, 4 dobras"),
            "Durnin JVGA, Womersley J. Body fat assessed from total body density and its estimation from skinfold "
            "thickness: measurements on 481 men and women aged from 16 to 72 years. Br J Nutr 1974;32:77-97.",
            ("sex", "age_months", *DW_SITES),
            _applies(DW_SITES, None, 17, 72),
            _durnin_womersley,
            constants=DW_TABLE,
        )
    ),
    register(
        FormulaSpec(
            "bodycomp.petroski_male",
            1,
            "density",
            _("Petroski, 4 dobras (homens)"),
            "Petroski EL. Desenvolvimento e validação de equações generalizadas para a estimativa da densidade "
            "corporal em adultos. Tese (Doutorado), UFSM, 1995.",
            ("sex", "age_months", *PETROSKI_MALE_SITES),
            _applies(PETROSKI_MALE_SITES, "male", 18, 66),
            _petroski_male,
        )
    ),
    register(
        FormulaSpec(
            "bodycomp.petroski_female",
            1,
            "density",
            _("Petroski, 4 dobras (mulheres)"),
            "Petroski EL. Desenvolvimento e validação de equações generalizadas para a estimativa da densidade "
            "corporal em adultos. Tese (Doutorado), UFSM, 1995.",
            ("sex", "age_months", *PETROSKI_FEMALE_SITES),
            _applies(PETROSKI_FEMALE_SITES, "female", 18, 51),
            _petroski_female,
        )
    ),
)
FAULKNER = register(
    FormulaSpec(
        "bodycomp.faulkner",
        1,
        "fat_percent",
        _("Faulkner, 4 dobras"),
        "Faulkner JA. Physiology of swimming and diving. In: Falls H, ed. Exercise Physiology. Baltimore: Academic "
        "Press, 1968.",
        ("sex", "age_months", *FAULKNER_SITES),
        _applies(FAULKNER_SITES, None, 18, 80),
        _faulkner,
    )
)
SIRI = register(
    FormulaSpec(
        "fat.siri",
        1,
        "fat_from_density",
        _("Siri"),
        "Siri WE. Body composition from fluid spaces and density: analysis of methods. In: Brozek J, Henschel A, eds. "
        "Techniques for measuring body composition. Washington: National Academy of Sciences, 1961:223-44.",
        ("body_density",),
        _density_applies,
        _siri,
    )
)
BROZEK = register(
    FormulaSpec(
        "fat.brozek",
        1,
        "fat_from_density",
        _("Brozek"),
        "Brozek J, Grande F, Anderson JT, Keys A. Densitometric analysis of body composition: revision of some "
        "quantitative assumptions. Ann N Y Acad Sci 1963;110:113-40.",
        ("body_density",),
        _density_applies,
        _brozek,
    )
)


@dataclass(frozen=True, slots=True)
class CompositionResult:
    """One protocol computed: the formula versions used, the density (when it has one) and the fat and lean mass."""

    protocol_code: str
    protocol_version: int
    fat_formula: str
    fat_formula_version: int
    body_density: Decimal | None
    fat_percent: Decimal
    fat_mass_kg: Decimal | None
    lean_mass_kg: Decimal | None
    checked: bool


def compose(protocol_code: str, values: Mapping[str, Any], *, fat_formula: str = "fat.siri") -> CompositionResult:
    """Run a protocol (newest version) and, for a density protocol, the density-to-fat formula; masses from the weight."""
    from .registry import CONTEXT, get

    protocol = get(protocol_code)
    with localcontext(CONTEXT):
        if protocol.kind == "density":
            density = protocol.evaluate(values)
            fat = get(fat_formula)
            fat_percent = fat.evaluate({"body_density": density})
            fat_name, fat_version, checked = fat.code, fat.version, protocol.checked and fat.checked
        else:
            density = None
            fat_percent = protocol.evaluate(values)
            fat_name, fat_version, checked = "", 0, protocol.checked
        if not Decimal(0) < fat_percent < Decimal(75):
            raise FormulaError(str(_("Resultado fora do possível: confira as dobras.")))
        weight = values.get("weight_kg")
        fat_mass = lean_mass = None
        if weight not in (None, ""):
            fat_mass = decimal(weight, "weight_kg") * fat_percent / Decimal(100)
            lean_mass = decimal(weight, "weight_kg") - fat_mass
    return CompositionResult(
        protocol.code,
        protocol.version,
        fat_name,
        fat_version,
        density.quantize(Decimal("0.00001")) if density is not None else None,
        fat_percent.quantize(Decimal("0.1")),
        fat_mass.quantize(Decimal("0.1")) if fat_mass is not None else None,
        lean_mass.quantize(Decimal("0.1")) if lean_mass is not None else None,
        checked,
    )
