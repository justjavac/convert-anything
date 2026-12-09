#!/usr/bin/env python3
"""Install the convert-anything skill for humans and AI agents.

The installer copies the self-contained skill directory (including its bundled
Python runtime) into the skills directory of the selected agent, then runs the
skill's own doctor command to verify the installation.

Examples:
    python install.py                         # auto-detect agent, project scope
    python install.py --agent claude-code --global
    python install.py --target ./my-skills/convert-anything
    python install.py --with-deps             # also pip install the optional extras
    python install.py --json                  # machine-readable result for agents
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent
SOURCE = REPO_ROOT / "skills" / "convert-anything"

# Optional Python dependencies that unlock extra formats without any system
# package manager: SVG rasterization, PDF text, PDF rendering, 7z and HEIC.
OPTIONAL_PACKAGES = (
    "Pillow>=10.1",
    "resvg-py>=0.5",
    "pypdf>=5.0",
    "pypdfium2>=4.30",
    "py7zr>=0.21",
    "pillow-heif>=0.18",
)

PROJECT_BASES: dict[str, tuple[str, ...]] = {
    "workbuddy": (".workbuddy-ai/skills", ".workbuddy/skills"),
    "claude-code": (".claude/skills",),
    "codex": (".codex/skills",),
    "cursor": (".agents/skills",),
}
GLOBAL_BASES: dict[str, tuple[Path, ...]] = {
    "workbuddy": (Path.home() / ".workbuddy-ai" / "skills", Path.home() / ".workbuddy" / "skills"),
    "claude-code": (Path.home() / ".claude" / "skills",),
    "codex": (Path.home() / ".codex" / "skills",),
    "cursor": (Path.home() / ".agents" / "skills",),
}
AGENTS = tuple(PROJECT_BASES)


def _pick_existing(candidates: list[Path]) -> Path:
    for candidate in candidates:
        if candidate.parent.exists():
            return candidate
    return candidates[0]


def _detect_agent(global_scope: bool) -> str:
    if global_scope:
        for agent in AGENTS:
            if any(base.parent.exists() for base in GLOBAL_BASES[agent]):
                return agent
        return "workbuddy"
    cwd = Path.cwd()
    for agent in AGENTS:
        if any((cwd / base).parent.exists() for base in PROJECT_BASES[agent]):
            return agent
    return "workbuddy"


def _default_target(agent: str, global_scope: bool) -> Path:
    if global_scope:
        return _pick_existing(list(GLOBAL_BASES[agent])) / "convert-anything"
    cwd = Path.cwd()
    return _pick_existing([cwd / base for base in PROJECT_BASES[agent]]) / "convert-anything"


def _run_doctor(target: Path) -> tuple[dict[str, Any] | None, str]:
    wrapper = target / "scripts" / "convert.py"
    process = subprocess.run(
        [sys.executable, str(wrapper), "doctor", "--json"],
        capture_output=True,
        text=True,
    )
    if process.returncode != 0:
        return None, process.stderr.strip() or process.stdout.strip()
    try:
        return json.loads(process.stdout), ""
    except json.JSONDecodeError as exc:
        return None, f"doctor returned non-JSON output: {exc}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--agent", choices=AGENTS, help="Target agent; auto-detected by default")
    parser.add_argument("--global", dest="global_scope", action="store_true", help="Install into the user home")
    parser.add_argument("--target", type=Path, help="Exact destination directory, overrides --agent/--global")
    parser.add_argument("--force", action="store_true", help="Replace an existing installation")
    parser.add_argument(
        "--with-deps",
        action="store_true",
        help="Install the optional Python extras (SVG, PDF, 7z, HEIC) with pip",
    )
    parser.add_argument("--json", action="store_true", help="Print a machine-readable result")
    parser.add_argument("--dry-run", action="store_true", help="Show the destination without copying")
    args = parser.parse_args(argv)

    if not SOURCE.is_dir() or not (SOURCE / "SKILL.md").is_file():
        print(f"error: skill source not found at {SOURCE}", file=sys.stderr)
        return 1

    agent = args.agent or _detect_agent(args.global_scope)
    scope = "global" if args.global_scope else "project"
    target = (args.target.resolve() if args.target else _default_target(agent, args.global_scope)).resolve()

    if args.dry_run:
        report = {"status": "dry-run", "agent": agent, "scope": scope, "target": str(target)}
        print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else f"Would install to {target}")
        return 0

    if target.exists():
        if not args.force:
            print(
                f"error: {target} already exists; pass --force to replace it",
                file=sys.stderr,
            )
            return 1
        shutil.rmtree(target)

    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(
        SOURCE,
        target,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )

    doctor, error = _run_doctor(target)
    if args.with_deps:
        # pip skips satisfied requirements, so this is idempotent.
        subprocess.run(
            [sys.executable, "-m", "pip", "install", *OPTIONAL_PACKAGES],
            check=False,
        )
        doctor, error = _run_doctor(target)

    files = sorted(str(path.relative_to(target)) for path in target.rglob("*") if path.is_file())
    report: dict[str, Any] = {
        "status": "ok" if doctor else "verification-failed",
        "agent": agent,
        "scope": scope,
        "target": str(target),
        "files": files,
        "doctor": doctor,
    }
    if error:
        report["error"] = error
    if doctor:
        missing_binaries = [
            name
            for name in ("ffmpeg", "tesseract")
            if not doctor["dependencies"].get(name)
        ]
        if missing_binaries:
            report["hint"] = (
                "Install system binaries to unlock more formats: "
                + ", ".join(missing_binaries)
                + " (run the installed scripts/convert.py doctor for platform commands)."
            )

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"Installed convert-anything for {agent} ({scope}) at {target}")
        print(f"Copied {len(files)} files; bundled runtime is self-contained.")
        if doctor:
            missing = [name for name, ok in doctor["dependencies"].items() if not ok]
            print("doctor: OK" if not missing else "doctor: missing optional deps -> " + ", ".join(missing))
        if error:
            print("verification error: " + error, file=sys.stderr)
    return 0 if doctor else 1


if __name__ == "__main__":
    raise SystemExit(main())
