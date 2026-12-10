#!/usr/bin/env python3
"""Verify the bundled skill runtime matches the source package.

The skill is installed standalone via `npx skills add`, so its bundled copy of
`convert_anything/` must stay identical to the repository package. This script
fails with a diff when they drift, so CI catches a forgotten sync.

Usage: python scripts/check_sync.py
"""

from __future__ import annotations

import filecmp
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "convert_anything"
BUNDLED = ROOT / "skills" / "convert-anything" / "scripts" / "convert_anything"


def _python_files(base: Path) -> dict[str, Path]:
    if not base.is_dir():
        return {}
    return {
        str(path.relative_to(base)): path
        for path in base.rglob("*.py")
        if "__pycache__" not in path.parts
    }


def main() -> int:
    source = _python_files(SOURCE)
    bundled = _python_files(BUNDLED)
    only_source = sorted(set(source) - set(bundled))
    only_bundled = sorted(set(bundled) - set(source))
    different = sorted(
        name
        for name in set(source) & set(bundled)
        if not filecmp.cmp(source[name], bundled[name], shallow=False)
    )
    if not only_source and not only_bundled and not different:
        print(f"runtime in sync: {len(source)} modules")
        return 0

    print("ERROR: bundled skill runtime is out of sync with convert_anything/", file=sys.stderr)
    for name in only_source:
        print(f"  missing from skill: {name}", file=sys.stderr)
    for name in only_bundled:
        print(f"  extra in skill:     {name}", file=sys.stderr)
    for name in different:
        print(f"  content differs:    {name}", file=sys.stderr)
    print(
        "  fix: copy changed files from convert_anything/ to "
        "skills/convert-anything/scripts/convert_anything/",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
