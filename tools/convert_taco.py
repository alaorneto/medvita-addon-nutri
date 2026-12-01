"""Convert the official TACO sheet, saved as CSV, into the canonical CSV of ``load_food_table``.

    python tools/convert_taco.py oficial.csv taco.csv [--groups grupos.csv]

See ``tools/food_tables.py`` for the conventions and ``tools/README.md`` for the official source.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from food_tables import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main("taco"))
