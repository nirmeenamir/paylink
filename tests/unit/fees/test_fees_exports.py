"""The Fees public interface: what other modules import from ``src.fees``."""

from __future__ import annotations

import asyncio
from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest

import src.fees as fees
from src.shared.money import Money
from tests.fakes.fees_repos import InMemoryFeeRuleRepository, InMemoryLimitConfigRepository

pytestmark = pytest.mark.unit

TODAY = date(2026, 12, 16)
SERVICE = uuid4()

REQUIRED = {
    "FeeService",
    "FeeAdminService",
    "FeeQuote",
    "FeeRuleConfig",
    "LimitConfig",
    "FeeRule",
    "calculate_commission",
    "build_fee_service",
    "CommissionService",
    "build_commission_service",
}


def test_the_public_interface_names_are_exported():
    assert REQUIRED <= set(fees.__all__)
    for name in fees.__all__:
        assert hasattr(fees, name)


def test_a_quote_can_be_built_from_the_public_interface_alone():
    rule = fees.FeeRuleConfig(
        id=uuid4(), service_id=SERVICE, fee_type="fixed", fixed_amount=Money("2.50")
    )
    service = fees.FeeService(
        rules=InMemoryFeeRuleRepository([rule]),
        limits=InMemoryLimitConfigRepository(),
        commission_rate=Decimal("0.40"),
    )

    quote = asyncio.run(service.quote(SERVICE, Money("350.00"), TODAY))

    assert isinstance(quote, fees.FeeQuote)
    assert quote.fee == Money("2.50")
    assert quote.total == Money("352.50")
    assert fees.calculate_commission(Money("2.50"), Decimal("0.40")) == Money("1.00")
