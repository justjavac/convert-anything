#!/usr/bin/env python3
"""Self-contained CLI wrapper for the convert-anything skill.

The skill ships its own runtime under ``scripts/convert_anything/``, so it works
after ``npx skills add`` without access to the source repository or a pip
installation. Set ``CONVERT_ANYTHING_DEV=1`` to use a repository checkout instead.

Usage:
    python convert.py <cli arguments...>
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPTS_DIR.parents[2]

if os.environ.get("CONVERT_ANYTHING_DEV") == "1" and (REPO_ROOT / "convert_anything").is_dir():
    sys.path.insert(0, str(REPO_ROOT))
else:
    # Bundled runtime takes priority: the skill must work when installed alone.
    sys.path.insert(0, str(SCRIPTS_DIR))

from convert_anything.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
