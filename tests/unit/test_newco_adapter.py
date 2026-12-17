"""Drill: a new biller adapter stub implements the port and plugs into the factory."""

from __future__ import annotations

import pytest

from src.biller_integration.factory import BillerAdapterFactory
from src.biller_integration.newco import NewCoAdapter

pytestmark = pytest.mark.unit

PORT_METHODS = ("inquire_bill", "send_payment", "query_payment", "parse_callback")


def test_newco_adapter_implements_the_biller_adapter_port():
    adapter = NewCoAdapter("http://newco-mock:9005/", timeout=7.0)

    assert adapter.code == "NEWCO"
    assert adapter.base_url == "http://newco-mock:9005"
    assert adapter.timeout == 7.0
    for method_name in PORT_METHODS:
        assert callable(getattr(adapter, method_name))


def test_newco_adapter_can_be_registered_in_the_factory():
    factory = BillerAdapterFactory()
    factory.register(
        NewCoAdapter.code,
        lambda: NewCoAdapter("http://newco-mock:9005", timeout=7.0),
    )

    adapter = factory.get("NEWCO")

    assert isinstance(adapter, NewCoAdapter)
    assert factory.supported_codes() == ["NEWCO"]
