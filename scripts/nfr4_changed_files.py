#!/usr/bin/env python3
"""NFR-4 changed-file count.

Counts the files changed between two git revisions (default ``origin/main...HEAD``)
that are outside the Biller Integration module and configuration.

Allowed paths:
- ``src/biller_integration/`` (the Biller Integration module)
- ``config/``, ``.env.example`` and ``src/core/config.py`` (configuration)

Run:
    python scripts/nfr4_changed_files.py --base origin/main
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from collections.abc import Iterable

ALLOWED_PREFIXES = (
    "src/biller_integration/",
    "config/",
)
ALLOWED_FILES = frozenset({".env.example", "src/core/config.py"})


def is_allowed(path: str) -> bool:
    """True when the changed file belongs to Biller Integration or configuration."""
    return path in ALLOWED_FILES or path.startswith(ALLOWED_PREFIXES)


def outside_files(paths: Iterable[str]) -> list[str]:
    """Return the changed files that are outside Biller Integration and configuration."""
    return [path for path in paths if not is_allowed(path)]


def changed_files(base: str, head: str) -> list[str]:
    """Run ``git diff --name-only`` for the given revisions."""
    result = subprocess.run(
        ["git", "diff", "--name-only", f"{base}...{head}"],
        check=True,
        capture_output=True,
        text=True,
    )
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--base", default="origin/main", help="base git revision (default: origin/main)"
    )
    parser.add_argument("--head", default="HEAD", help="head git revision (default: HEAD)")
    args = parser.parse_args(argv)
    try:
        paths = changed_files(args.base, args.head)
    except subprocess.CalledProcessError as exc:
        print(f"git diff failed: {exc.stderr.strip()}", file=sys.stderr)
        return 2

    outside = outside_files(paths)
    allowed = len(paths) - len(outside)
    print(f"Changed files: {len(paths)} (allowed: {allowed}, outside: {len(outside)})")
    for path in outside:
        print(f"  OUTSIDE: {path}")
    if outside:
        print("NFR-4 FAILED: changed files outside Biller Integration and configuration.")
        return 1
    print("NFR-4 OK: all changed files are in Biller Integration or configuration.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
