"""Convert the official POF sheet of household measures, saved as CSV, into the CSV of ``load_household_measures``.

    python tools/convert_pof_measures.py oficial.csv medidas.csv

See ``tools/food_tables.py`` for the conventions and ``tools/README.md`` for the official source.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from food_tables import convert_measures  # noqa: E402

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Convert the official POF measures sheet (CSV) to the canonical CSV.")
    parser.add_argument("input", type=Path, help="the sheet Tab_Medidas Caseiras saved as CSV (UTF-8)")
    parser.add_argument("output", type=Path, help="the canonical CSV for load_household_measures")
    arguments = parser.parse_args()
    count = convert_measures(arguments.input, arguments.output)
    print(f"{count} measures written to {arguments.output}")
