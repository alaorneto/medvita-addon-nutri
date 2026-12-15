"""Convert an official composition table, exported as CSV, into the canonical CSV of ``load_food_table``.

Shared by ``convert_taco.py``, ``convert_pof.py`` and ``convert_pof_measures.py``; never shipped in a
package. The operator opens the official spreadsheet, saves the sheet of the composition as CSV
(UTF-8) and runs the converter. The columns are found by their header text (without accents and
case), so a reordered sheet still converts; a header split over up to three lines (the TACO's) is
joined first. Every header that is not mapped is listed on the standard error, for the operator to
check against ``med_foods/nutrients.py``. Cell conventions of the tables:

- ``NA``, ``*``, ``-`` and an empty cell: not analysed, written as unknown (empty);
- in the POF, ``-`` is a zero instead ("Dado numérico igual a zero não resultante de arredondamento",
  Convenções of IBGE, POF 2008-2009, Tabelas de composição nutricional, 2011), and ``..``, ``...``
  and ``x`` are unknown;
- ``Tr`` (trace, below the quantification limit): written as ``0``;
- decimal comma or dot;
- a food without any known value (the TACO's ``*``, values under review) is left out;
- anything else (a typing error of the official sheet, like ``,0,02``) is written as unknown and
  listed on the standard error: a value is never guessed.

The substitution group is not in the official tables: ``--groups`` names a CSV ``source_code;group_code``
written by a nutritionist; rows without one keep the group empty.
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
import unicodedata
from collections.abc import Iterable
from pathlib import Path

FIXED = ("source_code", "name", "group_code", "edible_fraction")
UNKNOWN = {"", "na", "*", "-", "--", "nd", "..", "...", "x"}
TRACE = {"tr", "traco", "tracos"}
IDENTITY = {"source_code", "name", "food_code", "food_name", "preparation_code", "preparation_name"}


def fold(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value or "")
    return " ".join("".join(char for char in decomposed if not unicodedata.combining(char)).lower().split())


# Header (folded) -> canonical column. The first match by prefix wins, so the more specific come first.
# TACO: 4th edition, sheet "CMVCol taco3". POF: 2008-2009, sheet "Tabela de Composição".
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
    ("lipideos totais (g)", "lipid_g"),
    ("carboidrato (g)", "carbohydrate_g"),
    ("fibra alimentar total (g)", "fiber_g"),
    ("colesterol (mg)", "cholesterol_mg"),
    ("ag saturados (g)", "saturated_g"),
    ("acidos graxos saturados (g)", "saturated_g"),
    ("acidos graxos monoinsaturados (g)", "monounsaturated_g"),
    ("acidos graxos poliinsaturados (g)", "polyunsaturated_g"),
    ("acido graxo poliinsaturado 18:", None),
    ("acidos graxos trans total (g)", "trans_g"),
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
    ("vitamina a (equivalente de atividade de retinol) (mcg)", "vitamin_a_rae_mcg"),
    ("retinol (mcg)", None),
    ("tiamina (mg)", "thiamin_mg"),
    ("tiamina (vitamina b1) (mg)", "thiamin_mg"),
    ("riboflavina (mg)", "riboflavin_mg"),
    ("riboflavina (vitamina b2) (mg)", "riboflavin_mg"),
    ("niacina (ne) (mg)", None),
    ("equivalente de niacina", None),
    ("niacina (mg)", "niacin_mg"),
    ("niacina (vitamina b3) (mg)", "niacin_mg"),
    ("piridoxina (mg)", "pyridoxine_mg"),
    ("piridoxina (vitamina b6) (mg)", "pyridoxine_mg"),
    ("cobalamina (mcg)", "cobalamin_mcg"),
    ("cobalamina (vitamina b12) (mcg)", "cobalamin_mcg"),
    ("folato (dfe) (mcg)", "folate_dfe_mcg"),
    ("folato (equivalente dietetico de folato) (mcg)", "folate_dfe_mcg"),
    ("vitamina d (mcg)", "vitamin_d_mcg"),
    ("vitamina d (calciferol) (mcg)", "vitamin_d_mcg"),
    ("vitamina e (mg)", "vitamin_e_mg"),
    ("vitamina e (total de alpha-tocopherol) (mg)", "vitamin_e_mg"),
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


def cell(value: str, *, dash_is_zero: bool = False) -> str:
    text = (value or "").strip()
    if dash_is_zero and text == "-":
        return "0"
    if fold(text) in UNKNOWN:
        return ""
    if fold(text) in TRACE:
        return "0"
    number = text.replace(",", ".")
    if not re.fullmatch(r"\d+(\.\d+)?", number):
        print(f"not a number, written as unknown: {text!r}", file=sys.stderr)
        return ""
    return number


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


def joined(rows: list[list[str]]) -> list[str]:
    """One header from header lines stacked column by column ("Carbo-" over "idrato" is "Carboidrato")."""
    width = max(len(row) for row in rows)
    header = []
    for position in range(width):
        text = ""
        for row in rows:
            part = row[position].strip() if position < len(row) else ""
            if not part:
                continue
            text = text[:-1] + part if text.endswith("-") else f"{text} {part}".strip()
        header.append(text)
    return header


def find_header(rows: list[list[str]], starts: tuple[str, ...], *, limit: int = 12) -> tuple[int, list[str]]:
    """The index of the last header line and the header, joining up to three stacked lines."""
    for index in range(min(limit, len(rows))):
        for span in (1, 2, 3):
            if index + span > len(rows):
                break
            header = joined(rows[index : index + span])
            if any(fold(item).startswith(starts) for item in header):
                return index + span - 1, header
    raise SystemExit(f"Header line not found (expected a column starting with {' or '.join(starts)}).")


def sentence(value: str) -> str:
    """An upper case official name in sentence case (``ARROZ (POLIDO)`` -> ``Arroz (polido)``)."""
    text = " ".join(value.split())
    return text[:1].upper() + text[1:].lower() if text.isupper() else text


def convert(source: str, path: Path, output: Path, groups: Path | None) -> int:
    rows = read_rows(path)
    header_index, header = find_header(rows, ("numero do alimento", "codigo do alimento"))
    mapping, unmapped = column_map(header, TACO if source == "taco" else POF)
    for title in unmapped:
        print(f"unmapped column: {title}", file=sys.stderr)
    group_of = read_groups(groups)
    nutrient_columns = [column for column in mapping.values() if column not in IDENTITY]
    records = []
    for row in rows[header_index + 1 :]:
        values = {
            column: (row[position] if position < len(row) else "").strip()
            for position, column in mapping.items()
            if column in IDENTITY
        }
        if source == "pof":
            if not values.get("food_code", "").isdigit():
                continue  # the source note under the POF sheet
            code = values["food_code"] + (f"-{values['preparation_code']}" if values.get("preparation_code") else "")
            preparation = row_text(row, mapping, "preparation_name")
            if fold(preparation) == "nao se aplica":
                preparation = ""
            name = ", ".join(sentence(part) for part in (row_text(row, mapping, "food_name"), preparation) if part)
        else:
            code = values.get("source_code", "")
            name = row_text(row, mapping, "name")
            if not code.isdigit():
                continue  # category title lines of the TACO sheet
        for position, column in mapping.items():
            if column not in IDENTITY:
                text = row[position] if position < len(row) else ""
                values[column] = cell(text, dash_is_zero=source == "pof")
        if not any(values.get(column) for column in nutrient_columns):
            print(f"no known value, left out: {code} {name}", file=sys.stderr)
            continue
        values.update({"source_code": code, "name": name, "group_code": group_of.get(code, ""), "edible_fraction": ""})
        records.append(values)
    return write_canonical(output, records, nutrient_columns)


def row_text(row: list[str], mapping: dict[int, str], column: str) -> str:
    position = next((index for index, name in mapping.items() if name == column), None)
    return " ".join((row[position] if position is not None and position < len(row) else "").split())


MEASURES = (
    ("codigo do alimento", "food_code"),
    ("codigo da preparacao", "preparation_code"),
    ("descricao do tipo de medida padrao", None),
    ("descricao do tipo de medida", "label"),
    ("quantidade em gramas", "grams"),
)
# Measures that are units of mass, not household measures.
NOT_HOUSEHOLD = {"grama", "quilo"}


def convert_measures(path: Path, output: Path) -> int:
    """The POF table of household measures (``Tab_Medidas Caseiras``) as ``source_code;label;grams``.

    The code is the one of ``convert_pof``: food code and preparation code. ``GRAMA`` and ``QUILO``
    are left out, and so is a row without grams (listed on the standard error).
    """
    rows = read_rows(path)
    header_index, header = find_header(rows, ("codigo do alimento",))
    mapping, unmapped = column_map(header, MEASURES)
    for title in unmapped:
        print(f"unmapped column: {title}", file=sys.stderr)
    lines = [";".join(("source_code", "label", "grams"))]
    for number, row in enumerate(rows[header_index + 1 :], start=header_index + 2):
        values = {
            column: (row[position] if position < len(row) else "").strip() for position, column in mapping.items()
        }
        if not values.get("food_code", "").isdigit():
            continue
        label = sentence(values.get("label", ""))
        if fold(label) in NOT_HOUSEHOLD:
            continue
        grams = cell(values.get("grams", ""))
        if not grams:
            print(f"line {number}: no grams for {values['food_code']} {label}; left out", file=sys.stderr)
            continue
        code = values["food_code"] + (f"-{values['preparation_code']}" if values.get("preparation_code") else "")
        lines.append(";".join((code, label.replace(";", ","), grams)))
    output.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return len(lines) - 1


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
