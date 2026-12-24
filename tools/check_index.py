"""Confere um skeleton-index.json montado: os artefatos e, com --tag, a suíte publicada nela.

    python tools/check_index.py skeleton-index.json                # só os artefatos
    python tools/check_index.py skeleton-index.json --tag v0.7.0   # e a suíte dessa tag

Usado pelo ensaio do CI e pela publicação (#116), depois de `package validate-index`, que confere a
assinatura e o formato. Aqui se confere o que é deste repositório: todo artefato em "<tag>/<arquivo>"
e, com --tag, a suíte do suite.json da raiz com exatamente os membros dele, cada um na versão da
suíte e com o digest da entrada da app no índice.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def artifact_problems(catalog: dict[str, Any]) -> list[str]:
    found = []
    for item in [*catalog["entries"], *catalog.get("suites", [])]:
        tag, _, name = item["artifact"].partition("/")
        if not tag or not name or "/" in name:
            found.append(f"artifact fora de <tag>/<arquivo>: {item['artifact']}")
    return found


def suite_problems(catalog: dict[str, Any], suite: dict[str, Any], tag: str) -> list[str]:
    """What keeps ``suite`` (the suite.json) from being in ``catalog`` as published in ``tag``."""
    if catalog["catalog_version"] != 4:
        return [f"o índice está no formato {catalog['catalog_version']}, não no 4"]
    artifacts = {item["artifact"]: item for item in catalog.get("suites", [])}
    listed = artifacts.get(f"{tag}/{suite['suite_id']}-{suite['version']}.sksuite")
    if listed is None:
        return [f"a suíte {suite['suite_id']} {suite['version']} da {tag} não está no índice"]
    found = []
    optional = dict.fromkeys(suite["members"]["required"], False) | dict.fromkeys(suite["members"]["optional"], True)
    if {app_id: member["optional"] for app_id, member in listed["members"].items()} != optional:
        found.append(f"os membros da suíte no índice não são os do suite.json: {sorted(listed['members'])}")
    digests = {entry["artifact"]: entry["digest"] for entry in catalog["entries"]}
    for app_id, member in sorted(listed["members"].items()):
        if member["version"] != listed["version"]:
            found.append(f"{app_id} está na versão {member['version']}, não na da suíte")
        if digests.get(f"{tag}/{app_id}-{suite['version']}.skapp") != member["digest"]:
            found.append(f"o digest de {app_id} na suíte não é o da app no índice")
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("index", type=Path)
    parser.add_argument("--tag", help="tag em que a suíte do suite.json foi publicada")
    parser.add_argument("--suite", type=Path, default=Path("suite.json"))
    options = parser.parse_args(argv)

    catalog = json.loads(options.index.read_text(encoding="utf-8"))["catalog"]
    print("catálogo", catalog["catalog_version"], "geração", catalog["generation"])
    for entry in sorted(catalog["entries"], key=lambda item: (item["component_id"], item["version"])):
        print(entry["component_id"], entry["version"], entry["artifact"], entry["digest"])
    for listed in catalog.get("suites", []):
        print("suíte", listed["suite_id"], listed["version"], listed["artifact"], sorted(listed["members"]))
    found = artifact_problems(catalog)
    if options.tag:
        found += suite_problems(catalog, json.loads(options.suite.read_text(encoding="utf-8")), options.tag)
    for line in found:
        print(line, file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
