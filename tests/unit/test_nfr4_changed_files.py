"""Tests for the NFR-4 changed-file count script."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "nfr4_changed_files.py"
spec = importlib.util.spec_from_file_location("nfr4_changed_files", SCRIPT)
nfr4 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(nfr4)

ALLOWED = [
    "src/biller_integration/electroco.py",
    "src/biller_integration/config.py",
    "config/business.yaml",
    ".env.example",
    "src/core/config.py",
]
OUTSIDE = [
    "src/biller_integration_extra.py",
    "src/payment/services/processing.py",
    "tests/unit/test_electroco.py",
    "mocks/electroco/app.py",
    "docs/README.md",
    "config_extra/settings.yaml",
]


@pytest.mark.parametrize("path", ALLOWED)
def test_biller_integration_and_configuration_files_are_allowed(path):
    assert nfr4.is_allowed(path) is True


@pytest.mark.parametrize("path", OUTSIDE)
def test_other_files_are_outside(path):
    assert nfr4.is_allowed(path) is False


def test_outside_files_returns_only_the_outside_paths():
    assert nfr4.outside_files([*ALLOWED, *OUTSIDE]) == OUTSIDE


def test_main_fails_and_lists_outside_files(monkeypatch, capsys):
    monkeypatch.setattr(
        nfr4,
        "changed_files",
        lambda base, head: ["src/biller_integration/electroco.py", "README.md"],
    )

    exit_code = nfr4.main(["--base", "main"])

    assert exit_code == 1
    output = capsys.readouterr().out
    assert "Changed files: 2 (allowed: 1, outside: 1)" in output
    assert "OUTSIDE: README.md" in output


def test_main_passes_when_only_allowed_files_changed(monkeypatch, capsys):
    monkeypatch.setattr(
        nfr4,
        "changed_files",
        lambda base, head: ["src/biller_integration/electroco.py", ".env.example"],
    )

    exit_code = nfr4.main([])

    assert exit_code == 0
    output = capsys.readouterr().out
    assert "outside: 0" in output
    assert "NFR-4 OK" in output
