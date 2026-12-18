"""HC8: A new biller must be added

Required outcome: Only a new adapter + configuration are added; existing modules are unchanged.

Mock behaviour: not needed
Code owner:     Sama (adapter + config only)
"""

from __future__ import annotations

import ast
import asyncio
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from src.biller_integration.aquaco import AquaCoAdapter
from src.biller_integration.config import BillerSettings
from src.biller_integration.electroco import ElectroCoAdapter
from src.biller_integration.factory import build_default_factory
from src.biller_integration.topupnet import TopUpNetAdapter
from src.payment.ports.biller import (
    BillerCallback,
    BillerOutcome,
    BillerPaymentRequest,
    BillerResult,
    BillInquiryResult,
)
from src.shared.money import Money

pytestmark = [pytest.mark.hard_case, pytest.mark.integration]

SETTINGS = BillerSettings(
    electroco_base_url="http://electro.test:1",
    electroco_api_version="v1",
    aquaco_base_url="http://aqua.test:2",
    topupnet_base_url="http://topup.test:3",
    topupnet_callback_url="http://app.test/callbacks/topupnet",
)


class NetCoAdapter:
    """A brand-new biller. Nothing outside Biller Integration knows its protocol."""

    code = "NETCO"

    def __init__(self, base_url: str, *, timeout: float) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    async def inquire_bill(self, fields: Mapping[str, str]) -> BillInquiryResult:
        raise NotImplementedError("NetCo inquiry is not needed for hard case 8")

    async def send_payment(self, request: BillerPaymentRequest) -> BillerResult:
        return BillerResult(
            outcome=BillerOutcome.CONFIRMED,
            biller_transaction_id=f"NET-{request.reference}",
        )

    async def query_payment(self, reference: str) -> BillerResult:
        return BillerResult(outcome=BillerOutcome.TIMEOUT)

    def parse_callback(self, payload: Mapping[str, Any]) -> BillerCallback:
        raise NotImplementedError("NetCo does not use callbacks")


def _payment_request() -> BillerPaymentRequest:
    return BillerPaymentRequest(
        reference="PL-20261210-000123",
        fields={"account_number": "NET-ACCOUNT-1"},
        bill_reference="NET-BILL-1",
        amount=Money("100.00"),
    )


def _imports(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


class TestHC8:
    def test_hc8_new_biller(self):
        # Given: the existing factory and its three live billers
        factory = build_default_factory(SETTINGS, timeout=10.0)
        assert factory.supported_codes() == ["AQUACO", "ELECTROCO", "TOPUPNET"]

        # When: the new adapter is registered (adapter + configuration only)
        netco = NetCoAdapter("http://netco-mock:9005", timeout=10.0)
        factory.register(NetCoAdapter.code, lambda: netco)

        # Then: the new biller works through the same port
        adapter = factory.get("NETCO")
        assert adapter is netco
        assert factory.supported_codes() == ["AQUACO", "ELECTROCO", "NETCO", "TOPUPNET"]
        result = asyncio.run(adapter.send_payment(_payment_request()))
        assert result.outcome == BillerOutcome.CONFIRMED
        assert result.biller_transaction_id == "NET-PL-20261210-000123"

        # And: the billers that were already there are not affected
        assert isinstance(factory.get("ELECTROCO"), ElectroCoAdapter)
        assert isinstance(factory.get("AQUACO"), AquaCoAdapter)
        assert isinstance(factory.get("TOPUPNET"), TopUpNetAdapter)

    def test_hc8_existing_modules_never_import_biller_adapters_or_factory(self):
        """Only Biller Integration and configuration change when a biller is added."""
        src = Path(__file__).resolve().parents[2] / "src"
        biller_module = "biller_integration"
        concrete_parts = {
            f"src.{biller_module}.{name}"
            for name in ("aquaco", "electroco", "factory", "newco", "routes", "topupnet", "ports")
        }
        offenders = [
            str(path.relative_to(src))
            for path in src.rglob("*.py")
            if biller_module not in path.parts
            and path.name != "main.py"
            and any(
                name in concrete_parts or name.startswith(tuple(f"{part}." for part in concrete_parts))
                for name in _imports(path)
            )
        ]

        assert offenders == []
