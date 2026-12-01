"""Convert an official composition table, exported as CSV, into the canonical CSV of ``load_food_table``.

Shared by ``convert_taco.py`` and ``convert_pof.py``; never shipped in a package. The operator
opens the official spreadsheet, saves the sheet of the composition as CSV (UTF-8) and runs the
converter. The columns are found by their header text (without accents and case), so a reordered
sheet still converts; every header that is not mapped is listed on the standard error, for the
operator to check against ``med_foods/nutrients.py``. Cell conventions of the tables:

- ``NA``, ``*``, ``-`` and an empty cell: not analysed, written as unknown (empty);
- ``Tr`` (trace, below the quantification limit): written as ``0``;
- decimal comma or dot.

The substitution group is not in the official tables: ``--groups`` names a CSV ``source_code;group_code``
written by a nutritionist; rows without one keep the group empty.
"""

from __future__ import annotations

import argparse
import csv
import sys
import unicodedata
from collections.abc import Iterable
from pathlib import Path

FIXED = ("source_code", "name", "group_code", "edible_fraction")
UNKNOWN = {"", "na", "*", "-", "--", "nd"}
TRACE = {"tr", "traco", "tracos"}
IDENTITY = {"source_code", "name", "food_code", "food_name", "preparation_code", "preparation_name"}


def fold(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value or "")
    return " ".join("".join(char for char in decomposed if not unicodedata.combining(char)).lower().split())


# Header (folded) -> canonical column. The first match by prefix wins, so the more specific come first.
TACO = (
    ("numero do alimento", "source_code"),
    ("descricao dos alimentos", "name"),
    ("energia (kcal)", "energy_kcal"),
    ("proteina (g)", "protein_g"),
    ("lipideos (g)", "lipid_g"),
    ("colesterol (mg)", "cholesterol_mg"),
    ("carboidrato (g)", "carbohydrate_g"),
    ("fibra alimentar (g)", "fiber_g"),
    ("calcio (mg)", "calcium_mg"),
    ("magnesio (mg)", "magnesium_mg"),
    ("manganes (mg)", "manganese_mg"),
    ("fosforo (mg)", "phosphorus_mg"),
    ("ferro (mg)", "iron_mg"),
    ("sodio (mg)", "sodium_mg"),
    ("potassio (mg)", "potassium_mg"),
    ("cobre (mg)", "copper_mg"),
    ("zinco (mg)", "zinc_mg"),
    ("rae (mcg)", "vitamin_a_rae_mcg"),
    ("tiamina (mg)", "thiamin_mg"),
    ("riboflavina (mg)", "riboflavin_mg"),
    ("piridoxina (mg)", "pyridoxine_mg"),
    ("niacina (mg)", "niacin_mg"),
    ("vitamina c (mg)", "vitamin_c_mg"),
)
POF = (
    ("codigo do alimento", "food_code"),
    ("descricao do alimento", "food_name"),
    ("codigo da preparacao", "preparation_code"),
    ("descricao da preparacao", "preparation_name"),
    ("energia (kcal)", "energy_kcal"),
    ("proteina (g)", "protein_g"),
    ("lipidios totais (g)", "lipid_g"),
    ("carboidrato (g)", "carbohydrate_g"),
    ("fibra alimentar total (g)", "fiber_g"),
    ("colesterol (mg)", "cholesterol_mg"),
    ("ag saturados (g)", "saturated_g"),
    ("ag monoinsaturados (g)", "monounsaturated_g"),
    ("ag poli-insaturados (g)", "polyunsaturated_g"),
    ("ag poliinsaturados (g)", "polyunsaturated_g"),
    ("ag trans total (g)", "trans_g"),
    ("acucar total (g)", "total_sugar_g"),
    ("acucar de adicao (g)", "added_sugar_g"),
    ("calcio (mg)", "calcium_mg"),
    ("magnesio (mg)", "magnesium_mg"),
    ("manganes (mg)", "manganese_mg"),
    ("fosforo (mg)", "phosphorus_mg"),
    ("ferro (mg)", "iron_mg"),
    ("sodio de adicao (mg)", None),
    ("sodio (mg)", "sodium_mg"),
    ("potassio (mg)", "potassium_mg"),
    ("cobre (mg)", "copper_mg"),
    ("zinco (mg)", "zinc_mg"),
    ("selenio (mcg)", "selenium_mcg"),
    ("vitamina a (rae) (mcg)", "vitamin_a_rae_mcg"),
    ("tiamina (mg)", "thiamin_mg"),
    ("riboflavina (mg)", "riboflavin_mg"),
    ("niacina (ne) (mg)", None),
    ("niacina (mg)", "niacin_mg"),
    ("piridoxina (mg)", "pyridoxine_mg"),
    ("cobalamina (mcg)", "cobalamin_mcg"),
    ("folato (dfe) (mcg)", "folate_dfe_mcg"),
    ("vitamina d (mcg)", "vitamin_d_mcg"),
    ("vitamina e (mg)", "vitamin_e_mg"),
    ("vitamina c (mg)", "vitamin_c_mg"),
)


def column_map(header: list[str], table: tuple[tuple[str, str | None], ...]) -> tuple[dict[int, str], list[str]]:
    """Which canonical column each header position feeds, and the headers left unmapped."""
    mapping: dict[int, str] = {}
    unmapped = []
    used: set[str] = set()
    for position, title in enumerate(header):
        folded = fold(title)
        target = next((column for prefix, column in table if folded.startswith(prefix)), "")
        if target is None:
            continue
        if not target or target in used:
            if folded:
                unmapped.append(title)
            continue
        mapping[position] = target
        used.add(target)
    return mapping, unmapped


def cell(value: str) -> str:
    text = (value or "").strip()
    if fold(text) in UNKNOWN:
        return ""
    if fold(text) in TRACE:
        return "0"
    return text.replace(",", ".")


def read_rows(path: Path) -> list[list[str]]:
    text = path.read_text(encoding="utf-8-sig")
    sample = text.splitlines()[:20]
    delimiter = max(";,\t", key=lambda char: sum(line.count(char) for line in sample))
    return [row for row in csv.reader(text.splitlines(), delimiter=delimiter) if any(item.strip() for item in row)]


def read_groups(path: Path | None) -> dict[str, str]:
    if path is None:
        return {}
    rows = read_rows(path)
    return {row[0].strip(): row[1].strip() for row in rows[1:] if len(row) >= 2}


def write_canonical(output: Path, records: Iterable[dict[str, str]], nutrient_columns: list[str]) -> int:
    lines = [";".join((*FIXED, *nutrient_columns))]
    count = 0
    for record in records:
        if ";" in record["name"]:
            record["name"] = record["name"].replace(";", ",")
        lines.append(";".join(record.get(column, "") for column in (*FIXED, *nutrient_columns)))
        count += 1
    output.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return count


def convert(source: str, path: Path, output: Path, groups: Path | None) -> int:
    rows = read_rows(path)
    header_index = next(
        (
            index
            for index, row in enumerate(rows)
            if any(fold(item).startswith(("numero do alimento", "codigo do alimento")) for item in row)
        ),
        None,
    )
    if header_index is None:
        raise SystemExit("Header line not found (expected 'Número do Alimento' or 'Código do alimento').")
    mapping, unmapped = column_map(rows[header_index], TACO if source == "taco" else POF)
    for title in unmapped:
        print(f"unmapped column: {title}", file=sys.stderr)
    group_of = read_groups(groups)
    nutrient_columns = [column for column in mapping.values() if column not in IDENTITY]
    records = []
    for row in rows[header_index + 1 :]:
        values = {column: cell(row[position]) if position < len(row) else "" for position, column in mapping.items()}
        if source == "pof":
            if not values.get("food_code"):
                continue
            code = values["food_code"] + (f"-{values['preparation_code']}" if values.get("preparation_code") else "")
            name = ", ".join(
                part
                for part in (row_text(row, mapping, "food_name"), row_text(row, mapping, "preparation_name"))
                if part
            )
        else:
            code = values.get("source_code", "")
            name = row_text(row, mapping, "name")
            if not code.isdigit():
                continue  # category title lines of the TACO sheet
        values.update({"source_code": code, "name": name, "group_code": group_of.get(code, ""), "edible_fraction": ""})
        records.append(values)
    return write_canonical(output, records, nutrient_columns)


def row_text(row: list[str], mapping: dict[int, str], column: str) -> str:
    position = next((index for index, name in mapping.items() if name == column), None)
    return " ".join((row[position] if position is not None and position < len(row) else "").split())


def main(source: str, argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=f"Convert the official {source.upper()} sheet (CSV) to the canonical CSV."
    )
    parser.add_argument("input", type=Path, help="the official sheet saved as CSV (UTF-8)")
    parser.add_argument("output", type=Path, help="the canonical CSV for load_food_table")
    parser.add_argument("--groups", type=Path, help="CSV source_code;group_code reviewed by a nutritionist")
    arguments = parser.parse_args(argv)
    count = convert(source, arguments.input, arguments.output, arguments.groups)
    print(f"{count} foods written to {arguments.output}")
    return 0
