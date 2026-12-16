"""Biller adapter factory (Factory pattern, ADR-001, hard case 8)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from src.biller_integration.aquaco import AquaCoAdapter
from src.biller_integration.config import BillerSettings
from src.biller_integration.electroco import ElectroCoAdapter
from src.biller_integration.factory import BillerAdapterFactory, build_default_factory
from src.biller_integration.topupnet import TopUpNetAdapter
from src.core.config import get_business_config
from src.payment.ports.biller import BillerAdapterProvider, BillerNotSupportedError

pytestmark = pytest.mark.unit

SETTINGS = BillerSettings(
    electroco_base_url="http://electro.test:1",
    electroco_api_version="v1",
    aquaco_base_url="http://aqua.test:2",
    topupnet_base_url="http://topup.test:3",
    topupnet_callback_url="http://app.test/callbacks/topupnet",
)


def default_factory(timeout: float = 7.0) -> BillerAdapterFactory:
    return build_default_factory(SETTINGS, timeout)


# --- the three live billers ---------------------------------------------


def test_default_factory_supports_the_three_live_billers():
    assert default_factory().supported_codes() == ["AQUACO", "ELECTROCO", "TOPUPNET"]


def test_electroco_adapter_is_built_from_settings():
    adapter = default_factory().get("ELECTROCO")

    assert isinstance(adapter, ElectroCoAdapter)
    assert adapter.base_url == "http://electro.test:1"
    assert adapter.api_version == "v1"
    assert adapter.timeout == 7.0


def test_aquaco_adapter_is_built_from_settings():
    adapter = default_factory().get("AQUACO")

    assert isinstance(adapter, AquaCoAdapter)
    assert adapter.base_url == "http://aqua.test:2"
    assert adapter.timeout == 7.0


def test_topupnet_adapter_is_built_from_settings():
    adapter = default_factory().get("TOPUPNET")

    assert isinstance(adapter, TopUpNetAdapter)
    assert adapter.base_url == "http://topup.test:3"
    assert adapter.callback_url == "http://app.test/callbacks/topupnet"
    assert adapter.timeout == 7.0


def test_timeout_comes_from_the_business_configuration_when_not_given():
    expected = float(get_business_config().payments.biller_timeout_seconds)

    adapter = build_default_factory(SETTINGS).get("ELECTROCO")

    assert adapter.timeout == expected


def test_adapter_is_built_once_and_reused():
    factory = default_factory()

    assert factory.get("AQUACO") is factory.get("AQUACO")


def test_each_adapter_reports_the_code_it_is_registered_under():
    factory = default_factory()

    for code in factory.supported_codes():
        assert factory.get(code).code == code


def test_factory_can_be_used_where_payment_asks_for_a_provider():
    assert isinstance(default_factory(), BillerAdapterProvider)


# --- unknown billers -----------------------------------------------------


def test_unknown_biller_is_a_clear_error():
    with pytest.raises(BillerNotSupportedError) as error:
        default_factory().get("NETCO")

    assert error.value.code == "BILLER_NOT_SUPPORTED"
    assert "NETCO" in error.value.message


def test_registering_the_same_code_twice_is_rejected():
    factory = default_factory()

    with pytest.raises(ValueError):
        factory.register("ELECTROCO", lambda: object())


@pytest.mark.parametrize("code", ["", "   "])
def test_registering_a_blank_code_is_rejected(code):
    with pytest.raises(ValueError):
        BillerAdapterFactory().register(code, lambda: object())


# --- hard case 8: a new biller ---------------------------------------------


class NewCoAdapter:
    """A biller nobody has heard of. Only this class and one register call."""

    code = "NEWCO"


@pytest.mark.hard_case
def test_hc8_new_biller_needs_only_an_adapter_and_a_registration():
    factory = default_factory()

    factory.register(NewCoAdapter.code, NewCoAdapter)

    assert isinstance(factory.get("NEWCO"), NewCoAdapter)
    assert factory.supported_codes() == ["AQUACO", "ELECTROCO", "NEWCO", "TOPUPNET"]
    # the billers that were already there are not affected
    assert isinstance(factory.get("ELECTROCO"), ElectroCoAdapter)
    assert isinstance(factory.get("AQUACO"), AquaCoAdapter)
    assert isinstance(factory.get("TOPUPNET"), TopUpNetAdapter)


# --- architecture rule (ADR-001) -------------------------------------------


def _imports(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


def test_payment_never_imports_biller_integration():
    """ADR-001: Payment owns the port and never imports a concrete adapter
    or the factory, so a new biller cannot force a change in Payment."""
    payment_dir = Path(__file__).resolve().parents[2] / "src" / "payment"

    offenders = [
        str(path.relative_to(payment_dir))
        for path in payment_dir.rglob("*.py")
        if any(name.startswith("src.biller_integration") for name in _imports(path))
    ]

    assert offenders == []
