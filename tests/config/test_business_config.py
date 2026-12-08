"""Pins every value in business.yaml.

If one of these tests fails, a business rule changed. Either the change was
intended (update EXPECTED below in the same commit) or it was a mistake.
"""

import os
from decimal import Decimal
from functools import reduce

import pytest
from pydantic import BaseModel

from src.core.config import BusinessConfig
from src.shared.money import Money

# (dotted path into BusinessConfig, expected value)
EXPECTED: list[tuple[str, object]] = [
    # money
    ("money.currency", "EGP"),
    ("money.decimal_places", 2),
    # limits
    ("limits.basic_daily_limit", Money("5000.00")),
    ("limits.verified_daily_limit", Money("30000.00")),
    ("limits.min_payment", Money("5.00")),
    ("limits.max_payment", Money("10000.00")),
    # fees
    ("fees.electricity_water.amount", Money("2.50")),
    ("fees.mobile_topup.percentage", Decimal("0.015")),
    ("fees.mobile_topup.min_fee", Money("1.00")),
    ("fees.internet.threshold", Money("200.00")),
    ("fees.internet.low_fee", Money("2.00")),
    ("fees.internet.high_fee", Money("4.00")),
    ("fees.promotion_fee", Money("0.00")),
    # commission
    ("commission.rate", Decimal("0.40")),
    # fraud
    ("fraud.velocity_max_payments", 5),
    ("fraud.velocity_window_seconds", 60),
    ("fraud.velocity_block_minutes", 10),
    # payments
    ("payments.biller_timeout_seconds", 10),
    ("payments.unknown_requery_attempts", 3),
    ("payments.unknown_requery_delays_minutes", (1, 5, 15)),
    # notifications
    ("notifications.max_retries", 3),
]


@pytest.fixture
def config(monkeypatch: pytest.MonkeyPatch) -> BusinessConfig:
    """A fresh config built from business.yaml only.

    PAYLINK_* env vars are removed so a developer's shell or CI environment
    can't override the YAML and make these tests lie. A new instance is built
    instead of using the lru_cache'd get_business_config(), so no state leaks
    between tests.
    """
    for key in list(os.environ):
        if key.startswith("PAYLINK_"):
            monkeypatch.delenv(key)
    return BusinessConfig()


def _leaf_paths(model: BaseModel, prefix: str = "") -> set[str]:
    paths: set[str] = set()
    for name in type(model).model_fields:
        value = getattr(model, name)
        path = f"{prefix}{name}"
        if isinstance(value, BaseModel):
            paths |= _leaf_paths(value, prefix=f"{path}.")
        else:
            paths.add(path)
    return paths


@pytest.mark.parametrize(
    ("path", "expected"),
    EXPECTED,
    ids=[path for path, _ in EXPECTED],
)
def test_business_value(config: BusinessConfig, path: str, expected: object) -> None:
    actual = reduce(getattr, path.split("."), config)
    assert actual == expected, f"{path}: expected {expected!r}, got {actual!r}"


def test_every_config_value_is_covered(config: BusinessConfig) -> None:
    """Fails when a setting is added or removed without updating EXPECTED."""
    expected_paths = {path for path, _ in EXPECTED}
    actual_paths = _leaf_paths(config)

    missing_from_tests = actual_paths - expected_paths
    stale_in_tests = expected_paths - actual_paths

    assert not missing_from_tests, f"Not pinned in EXPECTED: {sorted(missing_from_tests)}"
    assert not stale_in_tests, f"In EXPECTED but not in config: {sorted(stale_in_tests)}"
