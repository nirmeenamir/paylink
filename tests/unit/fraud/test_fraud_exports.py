"""The Fraud public interface: what the Payment module imports from ``src.fraud``."""

from __future__ import annotations

import asyncio

import pytest

import src.fraud as fraud
from src.shared.money import Money

pytestmark = pytest.mark.unit

REQUIRED = {
    "FraudChain",
    "FraudRequest",
    "FraudResult",
    "FraudCode",
    "FraudRule",
    "DailyLimitRule",
    "VelocityRule",
    "BlockedAccountRule",
    "AccountDirectory",
    "PaymentHistory",
    "LimitsProvider",
    "build_fraud_chain",
}


def test_the_public_interface_names_are_exported():
    assert REQUIRED <= set(fraud.__all__)
    for name in fraud.__all__:
        assert hasattr(fraud, name)


def test_a_request_passes_an_empty_chain_through_the_public_interface():
    request = fraud.FraudRequest(
        user_id="sara", amount=Money("10.00"), verification_level="basic"
    )

    result = asyncio.run(fraud.FraudChain([]).check(request))

    assert result.passed is True
    assert result == fraud.FraudResult.ok()


def test_the_rejection_codes_are_reachable_from_the_interface():
    assert fraud.FraudCode.DAILY_LIMIT_EXCEEDED == "DAILY_LIMIT_EXCEEDED"
    assert fraud.FraudCode.VELOCITY_EXCEEDED == "VELOCITY_EXCEEDED"
    assert fraud.FraudCode.ACCOUNT_BLOCKED == "ACCOUNT_BLOCKED"
