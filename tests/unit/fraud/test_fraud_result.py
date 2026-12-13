"""FraudResult: what a fraud check answers (pass, or fail with a clear reason)."""

from __future__ import annotations

import dataclasses

import pytest

from src.fraud.domain.models import FraudResult

pytestmark = pytest.mark.unit


def test_ok_result_passes_without_reason():
    result = FraudResult.ok()
    assert result.passed is True
    assert result.reason is None
    assert result.code is None


def test_rejected_result_has_code_and_reason():
    result = FraudResult.rejected("DAILY_LIMIT_EXCEEDED", "Daily limit exceeded")
    assert result.passed is False
    assert result.code == "DAILY_LIMIT_EXCEEDED"
    assert result.reason == "Daily limit exceeded"


def test_result_cannot_be_changed():
    result = FraudResult.ok()
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.passed = False  # type: ignore[misc]
