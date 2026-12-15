"""The official tables shipped in ``refdata/`` and the check of their SHA-256 (``refdata/README.md``).

``load_food_table --packaged`` and ``load_household_measures --packaged`` read them from here: a file
whose content no longer matches the line of ``refdata/SHA256SUMS`` is refused before anything is read.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

REFDATA = Path(__file__).resolve().parent / "refdata"

# source -> (file, version) of the packaged composition table and of its household measures.
TABLES = {"taco": ("taco_4ed.csv", "taco-4ed"), "pof": ("pof_2008_2009.csv", "pof-2008-2009")}
MEASURES = {"pof": ("pof_2008_2009_measures.csv", "pof-2008-2009")}


class PackagedFileError(ValueError):
    """A packaged file that is missing, not listed in ``SHA256SUMS`` or whose content changed."""


def expected_digests(root: Path = REFDATA) -> dict[str, str]:
    lines = (root / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    return {name.strip(): digest for digest, name in (line.split(maxsplit=1) for line in lines if line.strip())}


def checked(name: str, root: Path = REFDATA) -> Path:
    """The path of a packaged file, after its SHA-256 matches ``SHA256SUMS``."""
    path = root / name
    digest = expected_digests(root).get(name)
    if digest is None or not path.is_file():
        raise PackagedFileError(f"{name} is not a packaged file.")
    if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise PackagedFileError(f"{name} does not match refdata/SHA256SUMS; the package was changed.")
    return path
