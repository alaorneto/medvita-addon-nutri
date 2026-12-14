"""Copy a package with one byte of a member's payload changed, for the CI negative proof (#47).

Changing a byte at a fixed position of the archive (its middle, say) proves nothing on its own:
the byte may land on zip metadata that the validator rightly ignores, such as a local header's
date, and the package then still installs the same content. This script changes a byte inside the
stored data of one member, so a validator that checks the signed inventory has to refuse it.

    python tools/tamper_package.py package.skapp tampered.skapp [--member app/apps.py]

Without ``--member`` it picks the largest member under ``app/``. It prints the member it changed.
"""

import argparse
import struct
import sys
import zipfile
from pathlib import Path

LOCAL_HEADER = struct.Struct("<4s5H3L2H")
LOCAL_SIGNATURE = b"PK\x03\x04"


def payload_range(raw: bytes, info: zipfile.ZipInfo) -> tuple[int, int]:
    """Where the member's stored (possibly compressed) bytes are in the archive."""
    header = LOCAL_HEADER.unpack_from(raw, info.header_offset)
    if header[0] != LOCAL_SIGNATURE:
        raise SystemExit(f"{info.filename}: local header not found at its offset")
    name_length, extra_length = header[-2], header[-1]
    start = info.header_offset + LOCAL_HEADER.size + name_length + extra_length
    return start, start + info.compress_size


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("package", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--member", help="member whose payload is changed (default: largest under app/)")
    options = parser.parse_args(argv)

    raw = bytearray(options.package.read_bytes())
    with zipfile.ZipFile(options.package) as archive:
        members = [i for i in archive.infolist() if not i.is_dir() and i.compress_size > 0]
        if options.member:
            chosen = [i for i in members if i.filename == options.member]
        else:
            chosen = sorted((i for i in members if i.filename.startswith("app/")), key=lambda i: -i.compress_size)
        if not chosen:
            raise SystemExit("no member with a payload to change")
        info = chosen[0]
    start, end = payload_range(raw, info)
    raw[(start + end) // 2] ^= 0xFF
    options.output.write_bytes(raw)
    print(info.filename)
    return 0


if __name__ == "__main__":
    sys.exit(main())
