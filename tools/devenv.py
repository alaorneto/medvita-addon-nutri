"""Imprime as variáveis de ambiente de desenvolvimento do Medvita Nutri.

    eval "$(python tools/devenv.py)"                        # bash, zsh
    python tools/devenv.py --powershell | Invoke-Expression  # PowerShell

As apps entram por SKELETON_DEV_APPS, na ordem em que o Django as carrega: primeiro as quatro do
Medvita Core, de um checkout na tag MEDVITA_CORE_REF (por padrão em var/medvita-core, ignorado
pelo Git; outro lugar em MEDVITA_CORE_DIR), depois as apps daqui e a app de referência dos testes.
As first-party do núcleo de que o Core depende entram por SKELETON_BUNDLED_APPS. Os caminhos são
absolutos. O script nunca imprime senha: TEST_DATABASE_URL e TEST_MIGRATION_DATABASE_URL vêm do
ambiente ou do .env da raiz (ignorado pelo Git).
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORE_APPS = ("med_patients", "med_scheduling", "med_records", "med_finance")
# The apps of this repository, in load order (a dependency comes first). Each epic adds its own.
NUTRI_APPS: tuple[str, ...] = ("med_foods", "med_nutrition")
REFERENCE_APPS = ("tests/apps/nutri_reference",)
BUNDLED = ("calendar", "ledger")
CORE_DIR_ENV = "MEDVITA_CORE_DIR"


def core_ref() -> str:
    """The Medvita Core tag the CI installs (MEDVITA_CORE_REF in .github/workflows/ci.yml)."""
    text = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    match = re.search(r"^\s*MEDVITA_CORE_REF:\s*(\S+)\s*$", text, re.MULTILINE)
    if match is None:
        raise SystemExit("MEDVITA_CORE_REF não encontrado em .github/workflows/ci.yml")
    return match.group(1)


def core_dir() -> Path:
    configured = os.environ.get(CORE_DIR_ENV)
    return Path(configured).resolve() if configured else ROOT / "var" / "medvita-core"


def variables() -> dict[str, str]:
    core = core_dir()
    apps = [(core / app).as_posix() for app in CORE_APPS]
    apps += [(ROOT / app).as_posix() for app in NUTRI_APPS + REFERENCE_APPS]
    return {
        "DJANGO_SETTINGS_MODULE": "skeleton.testing.host.settings",
        "SKELETON_DEV_APPS": ",".join(apps),
        "SKELETON_BUNDLED_APPS": ",".join(BUNDLED),
        "SKELETON_TEST_ALLOW_SCHEMA_RESET": "1",
    }


def checkout_warning() -> str | None:
    """A comment line when the Core checkout is missing or not at the expected tag."""
    core, ref = core_dir(), core_ref()
    if not (core / "med_patients" / "manifest.json").is_file():
        return f"# falta o Medvita Core: git clone --depth 1 --branch {ref} https://github.com/alaorneto/medvita-core {core.as_posix()}"
    found = subprocess.run(
        ["git", "-C", str(core), "describe", "--tags", "--exact-match"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    if found != ref:
        return f"# o checkout do Medvita Core está em {found or 'outra revisão'}, não em {ref}: git -C {core.as_posix()} fetch --depth 1 origin tag {ref} && git -C {core.as_posix()} checkout {ref}"
    return None


def render(values: dict[str, str], *, powershell: bool) -> str:
    def quote(value: str) -> str:
        return "'" + value.replace("'", "''") + "'" if powershell else "'" + value.replace("'", "'\\''") + "'"

    lines = [
        f"$env:{name} = {quote(value)}" if powershell else f"export {name}={quote(value)}"
        for name, value in values.items()
    ]
    warning = checkout_warning()
    if warning:
        lines.append(warning)
    missing = [name for name in ("TEST_DATABASE_URL", "TEST_MIGRATION_DATABASE_URL") if not os.environ.get(name)]
    if missing and not (ROOT / ".env").is_file():
        lines.append(f"# defina {' e '.join(missing)} (veja docs/development.md)")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--powershell", action="store_true", help="formato $env: do PowerShell")
    arguments = parser.parse_args(argv)
    print(render(variables(), powershell=arguments.powershell))
    return 0


if __name__ == "__main__":
    sys.exit(main())
