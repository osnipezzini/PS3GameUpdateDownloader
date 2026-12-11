#!/usr/bin/env python3
"""Check loc/*.json against the keys used by the ps3gud package.

Reports (1) keys used in code but absent from en.json, (2) en.json keys never referenced
(informational), (3) keys missing from each translation. Writes ``missingstrings.txt``
(translations' missing entries, same format as the legacy script) unless ``--no-file``.
Exit status is 1 when code uses keys that en.json lacks.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KEY_RE = re.compile(r"""["']((?:window|msg)_[A-Za-z0-9_]+)["']""")
PREFIX_RE = re.compile(
    r"""["']((?:window|msg)_[A-Za-z0-9_]*_)["']"""
)  # dynamic keys, e.g. "window_x_" + name


def used_keys(package: Path) -> tuple[set[str], set[str]]:
    keys: set[str] = set()
    prefixes: set[str] = set()
    for path in package.rglob("*.py"):
        text = path.read_text(encoding="utf8")
        keys.update(KEY_RE.findall(text))
        prefixes.update(PREFIX_RE.findall(text))
    return keys, prefixes


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--loc-dir", type=Path, default=ROOT / "loc")
    ap.add_argument("--package", type=Path, default=ROOT / "ps3gud")
    ap.add_argument("--output", type=Path, default=ROOT / "missingstrings.txt")
    ap.add_argument("--no-file", action="store_true")
    args = ap.parse_args(argv)

    master = json.loads((args.loc_dir / "en.json").read_text(encoding="utf8"))
    keys, prefixes = used_keys(args.package)
    undefined = sorted(k for k in keys if k not in master and k not in prefixes)
    unused = sorted(
        k
        for k in master
        if k not in keys
        and not k.startswith("language_")
        and not any(k.startswith(p) for p in prefixes)
    )

    missing: dict[str, dict] = {}
    for f in sorted(args.loc_dir.glob("*.json")):
        if f.name == "en.json":
            continue
        loc = json.loads(f.read_text(encoding="utf8"))
        short = loc.get("language_short", {}).get("string", f.stem)
        missing[short] = {k: v for k, v in master.items() if k not in loc}

    print(f"keys used in code: {len(keys)}; keys in en.json: {len(master)}")
    print(f"used but missing from en.json: {len(undefined)}")
    for k in undefined:
        print(f"  {k}")
    print(f"in en.json but unused by code: {len(unused)}")
    for k in unused:
        print(f"  {k}")
    for short, miss in missing.items():
        print(f"{short}: {len(miss)} missing")
    if not args.no_file:
        args.output.write_text(
            json.dumps(missing, sort_keys=True, indent=4, ensure_ascii=False), encoding="utf8"
        )
        print(f"wrote {args.output}")
    return 1 if undefined else 0


if __name__ == "__main__":
    sys.exit(main())
