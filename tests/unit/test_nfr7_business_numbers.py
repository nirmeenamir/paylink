"""Tests for the NFR-7 literal-business-number source scan."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "nfr7_business_numbers.py"
CONFIG = ROOT / "config" / "business.yaml"
spec = importlib.util.spec_from_file_location("nfr7_business_numbers", SCRIPT)
nfr7 = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = nfr7
spec.loader.exec_module(nfr7)


def test_project_source_has_no_literal_business_numbers():
    assert nfr7.scan_source(ROOT / "src", CONFIG) == []


def test_scan_finds_hardcoded_business_values(tmp_path):
    (tmp_path / "hardcoded.py").write_text(
        "LIMIT = 5000\n"
        "FEE = \"2.50\"\n"
        "RATE = \"0.015\"\n"
        "WINDOW = 60\n",
        encoding="utf-8",
    )

    findings = nfr7.scan_source(tmp_path, CONFIG)

    assert [(finding.line, finding.value) for finding in findings] == [
        (1, 5000),
        (2, "2.50"),
        (3, "0.015"),
        (4, 60),
    ]


def test_docstrings_and_comments_are_ignored(tmp_path):
    (tmp_path / "documented.py").write_text(
        '"""Business values such as 5000 and 2.50 must come from configuration."""\n'
        "# 60 seconds and 0.015 are only mentioned in this comment\n"
        "VALUE = 1\n",
        encoding="utf-8",
    )

    assert nfr7.scan_source(tmp_path, CONFIG) == []


def test_main_fails_and_reports_hardcoded_values(tmp_path, capsys):
    (tmp_path / "hardcoded.py").write_text("LIMIT = 5000\n", encoding="utf-8")

    exit_code = nfr7.main(["--source", str(tmp_path), "--config", str(CONFIG)])

    assert exit_code == 1
    output = capsys.readouterr().out
    assert "NFR-7 FAILED" in output
    assert "5000" in output


def test_main_passes_when_source_is_clean(capsys):
    exit_code = nfr7.main(["--source", str(ROOT / "src"), "--config", str(CONFIG)])

    assert exit_code == 0
    assert "NFR-7 OK" in capsys.readouterr().out
