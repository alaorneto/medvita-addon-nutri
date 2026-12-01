"""The converters of the official composition tables (tools/, never packaged)."""

from __future__ import annotations

import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))

from food_tables import convert  # noqa: E402


def test_taco_sheet_to_canonical(tmp_path):
    sheet = tmp_path / "taco.csv"
    sheet.write_text(
        "\n".join(
            [
                "Tabela Brasileira de Composição de Alimentos;;;;;;",
                "Número do Alimento;Descrição dos alimentos;Umidade (%);Energia (kcal);Proteína (g);Lipídeos (g);Vitamina C (mg)",
                "Cereais e derivados;;;;;;",
                "1;Arroz, integral, cozido;70,1;124;2,6;1,0;NA",
                "2;Arroz, tipo 2;69,0;Tr;*;Tr;",
            ]
        ),
        encoding="utf-8",
    )
    groups = tmp_path / "groups.csv"
    groups.write_text("source_code;group_code\n1;cereals\n", encoding="utf-8")
    output = tmp_path / "out.csv"
    assert convert("taco", sheet, output, groups) == 2
    lines = output.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "source_code;name;group_code;edible_fraction;energy_kcal;protein_g;lipid_g;vitamin_c_mg"
    assert lines[1] == "1;Arroz, integral, cozido;cereals;;124;2.6;1.0;"


def test_pof_codes_join_food_and_preparation(tmp_path):
    sheet = tmp_path / "pof.csv"
    sheet.write_text(
        "\n".join(
            [
                "Código do alimento;Descrição do alimento;Código da preparação;Descrição da preparação;Energia (kcal);Sódio de adição (mg);Sódio (mg)",
                "6300101;Arroz polido;2;Cozido(a);128;300;1",
            ]
        ),
        encoding="utf-8",
    )
    output = tmp_path / "out.csv"
    assert convert("pof", sheet, output, None) == 1
    assert output.read_text(encoding="utf-8").splitlines() == [
        "source_code;name;group_code;edible_fraction;energy_kcal;sodium_mg",
        "6300101-2;Arroz polido, Cozido(a);;;128;1",
    ]
