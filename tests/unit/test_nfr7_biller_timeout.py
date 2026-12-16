"""NFR-7 Configurability: the biller timeout comes from configuration.

Changing the configured timeout changes the timeout the adapters use, without a
code change (docs/requirements.md NFR-7).
"""

from __future__ import annotations

import pytest

from src.biller_integration.config import BillerSettings
from src.biller_integration.factory import build_default_factory
from src.core.config import get_business_config

pytestmark = pytest.mark.unit


@pytest.fixture
def config_override(monkeypatch):
    """Set PAYLINK_* env overrides and refresh the cached BusinessConfig."""
    yield
    get_business_config.cache_clear()


def test_changing_the_biller_timeout_config_changes_the_adapters(monkeypatch):
    monkeypatch.setenv("PAYLINK_PAYMENTS__BILLER_TIMEOUT_SECONDS", "7")
    get_business_config.cache_clear()
    try:
        factory = build_default_factory(BillerSettings(env_file=None))

        assert factory.get("ELECTROCO").timeout == 7.0
    finally:
        get_business_config.cache_clear()
