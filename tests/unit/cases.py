"""The common reader of ``tests/unit/calc_cases/<code>.csv``: inputs, then ``expected`` and ``source``."""

from __future__ import annotations

from pathlib import Path

CASES = Path(__file__).resolve().parent / "calc_cases"


def read_cases(code: str) -> list[dict[str, str]]:
    lines = (CASES / f"{code}.csv").read_text(encoding="utf-8").splitlines()
    header = lines[0].split(";")
    assert header[-2:] == ["expected", "source"], f"{code}: the last columns are expected;source"
    rows = [dict(zip(header, line.split(";"), strict=True)) for line in lines[1:] if line]
    assert all(row["source"].strip() for row in rows), f"{code}: every case names its source"
    return rows
