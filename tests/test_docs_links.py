"""Every relative link and anchor of the repository's Markdown files points at something that exists (#46)."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
SKIP = {".venv", "var", "node_modules", ".git", "dist"}


def _slug(heading: str) -> str:
    text = re.sub(r"[`*_]", "", heading.strip().lower())
    return "".join(char for char in text if char.isalnum() or char in " -").replace(" ", "-")


def _anchors(path: Path) -> set[str]:
    return {_slug(line.lstrip("#")) for line in path.read_text(encoding="utf-8").splitlines() if line.startswith("#")}


def test_relative_links_and_anchors_exist():
    problems = []
    for path in sorted(ROOT.rglob("*.md")):
        if SKIP & set(path.relative_to(ROOT).parts):
            continue
        for target in LINK.findall(path.read_text(encoding="utf-8")):
            if target.startswith(("http://", "https://", "mailto:")):
                continue
            file_part, _, anchor = target.partition("#")
            destination = (path.parent / file_part).resolve() if file_part else path
            if not destination.exists():
                problems.append(f"{path.relative_to(ROOT)}: {target}")
            elif anchor and destination.suffix == ".md" and anchor not in _anchors(destination):
                problems.append(f"{path.relative_to(ROOT)}: {target} (anchor)")
    assert problems == [], "\n".join(problems)
