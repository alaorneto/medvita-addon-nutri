"""Install the core from the wheels attached to a published release of the Skeleton.

Since the core v0.21.0 the core depends on its protocol library (``skeleton-protocol``), which is
not on PyPI: ``pip install git+...`` of the core no longer resolves. The wheel of the core and the
one of the protocol come attached to the same release, listed in its ``SHA256SUMS``; the protocol's
version may differ from the core's. Each wheel is checked against that list before anything is
installed, and a wheel the list does not name is refused.

    python tools/install_core.py v0.27.0 pytest==9.2.0      # installs with this Python's pip
    python tools/install_core.py v0.27.0 --dest var/wheels  # only downloads and checks; prints paths

With ``--dest`` nothing is installed: the printed paths go to another installer
(``uv pip install --python .venv/Scripts/python.exe <paths>``, docs/development.md). Development
tool only: never part of a package.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

REPOSITORY = "alaorneto/skeleton"
_LINE = re.compile(r"^(?P<digest>[0-9a-f]{64}) {2}(?P<name>\S+)$")


def _fetch(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=60) as response:  # noqa: S310 - fixed https URL
        return response.read()


def wheels(sums: str, version: str) -> dict[str, str]:
    """The wheels to install, name -> SHA-256: the core's at ``version`` and at most one protocol."""
    listed = {}
    for line in sums.splitlines():
        match = _LINE.match(line.strip())
        if match:
            listed[match.group("name")] = match.group("digest")
    core = f"django_skeleton-{version}-py3-none-any.whl"
    if core not in listed:
        raise SystemExit(f"O SHA256SUMS da release não lista {core}.")
    protocol = [
        name for name in listed if re.fullmatch(r"skeleton_protocol-[0-9][0-9A-Za-z.+-]*-py3-none-any\.whl", name)
    ]
    if len(protocol) > 1:
        raise SystemExit("O SHA256SUMS da release lista mais de um wheel do protocolo.")
    return {name: listed[name] for name in [core, *protocol]}


def download(ref: str, directory: Path, repository: str = REPOSITORY) -> list[Path]:
    base = f"https://github.com/{repository}/releases/download/{ref}"
    expected = wheels(_fetch(f"{base}/SHA256SUMS").decode("utf-8"), ref.removeprefix("v"))
    paths = []
    for name, digest in expected.items():
        content = _fetch(f"{base}/{name}")
        if hashlib.sha256(content).hexdigest() != digest:
            raise SystemExit(f"{name}: o SHA-256 não confere com o SHA256SUMS da release.")
        path = directory / name
        path.write_bytes(content)
        paths.append(path)
    return paths


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("ref", help="tag da release do núcleo (vX.Y.Z)")
    parser.add_argument("--dest", type=Path, help="só baixa e confere os wheels nesta pasta")
    parser.add_argument("--repository", default=REPOSITORY)
    arguments, extra = parser.parse_known_args(argv)
    if arguments.dest is not None:
        arguments.dest.mkdir(parents=True, exist_ok=True)
        for path in download(arguments.ref, arguments.dest, arguments.repository):
            print(path)
        return 0
    with tempfile.TemporaryDirectory() as directory:
        paths = download(arguments.ref, Path(directory), arguments.repository)
        command = [sys.executable, "-m", "pip", "install", *map(str, paths), *extra]
        return subprocess.call(command)


if __name__ == "__main__":
    sys.exit(main())
