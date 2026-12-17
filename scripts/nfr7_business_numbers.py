#!/usr/bin/env python3
"""NFR-7 source scan for literal business numbers.

Reads business values from ``config/business.yaml`` and searches ``src/`` for
literal copies of them in Python code (docstrings and comments are ignored).
Money/decimal values are matched as their exact decimal string (for example
``"2.50"``); integer rules with a distinctive value (>= 6) and large integral
money values are matched as integer literals. Small integers are too common in
technical code (HTTP codes, sizes, loop counters) and are left to code review.

Run:
    python scripts/nfr7_business_numbers.py
"""

from __future__ import annotations

import argparse
import ast
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
MIN_DISTINCTIVE_INT = 6
MIN_LARGE_MONEY_INT = 1000


@dataclass(frozen=True)
class Finding:
    path: Path
    line: int
    value: object


def load_business_literals(config_path: Path) -> tuple[set[str], set[int]]:
    """Return the string and integer literals that represent configured business values."""
    data = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    strings: set[str] = set()
    integers: set[int] = set()

    def visit(value: object) -> None:
        if isinstance(value, dict):
            for item in value.values():
                visit(item)
        elif isinstance(value, list):
            for item in value:
                visit(item)
        elif isinstance(value, bool) or value is None:
            return
        elif isinstance(value, int):
            if value >= MIN_DISTINCTIVE_INT:
                integers.add(value)
        elif isinstance(value, float):
            strings.add(str(value))
        elif isinstance(value, str):
            try:
                decimal = Decimal(value)
            except InvalidOperation:
                return
            if decimal == 0:
                return
            strings.add(value)
            if decimal == decimal.to_integral_value() and decimal >= MIN_LARGE_MONEY_INT:
                integers.add(int(decimal))

    visit(data)
    return strings, integers


def _docstring_nodes(tree: ast.AST) -> set[int]:
    nodes: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                nodes.add(id(body[0].value))
    return nodes


def scan_source(
    source_root: Path, config_path: Path = ROOT / "config" / "business.yaml"
) -> list[Finding]:
    """Find literal copies of configured business values in Python files under source_root."""
    string_values, integer_values = load_business_literals(config_path)
    findings: list[Finding] = []
    for path in sorted(source_root.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        docstrings = _docstring_nodes(tree)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Constant) or id(node) in docstrings:
                continue
            if isinstance(node.value, str) and node.value in string_values:
                findings.append(Finding(path, node.lineno, node.value))
            elif type(node.value) is int and node.value in integer_values:
                findings.append(Finding(path, node.lineno, node.value))
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source",
        type=Path,
        default=ROOT / "src",
        help="source directory to scan (default: src)",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=ROOT / "config" / "business.yaml",
        help="business configuration file (default: config/business.yaml)",
    )
    args = parser.parse_args(argv)
    findings = scan_source(args.source, args.config)
    if not findings:
        print("NFR-7 OK: no literal business numbers found in source.")
        return 0
    print(f"NFR-7 FAILED: {len(findings)} literal business value(s) found in source:")
    for finding in findings:
        print(f"  {finding.path}:{finding.line}: {finding.value!r}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
