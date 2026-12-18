
from __future__ import annotations

from collections.abc import Callable

from src.biller_integration.aquaco import AquaCoAdapter
from src.biller_integration.config import BillerSettings, get_biller_settings
from src.biller_integration.electroco import ElectroCoAdapter
from src.biller_integration.topupnet import TopUpNetAdapter
from src.core.config import get_business_config
from src.payment.ports.biller import BillerAdapter, BillerNotSupportedError


class BillerAdapterFactory:
    def __init__(self) -> None:
        self._builders: dict[str, Callable[[], BillerAdapter]] = {}
        self._adapters: dict[str, BillerAdapter] = {}

    def register(self, code: str, builder: Callable[[], BillerAdapter]) -> None:
        """Teach the factory how to build the adapter of one biller."""
        if not code or not code.strip():
            raise ValueError("biller code must not be blank")
        if code in self._builders:
            raise ValueError(f"an adapter is already registered for {code}")
        self._builders[code] = builder

    def get(self, code: str) -> BillerAdapter:
        """The adapter of a biller. Adapters hold no state, so each one is
        built once and reused."""
        adapter = self._adapters.get(code)
        if adapter is not None:
            return adapter
        builder = self._builders.get(code)
        if builder is None:
            raise BillerNotSupportedError(f"No adapter is registered for biller {code}")
        adapter = builder()
        self._adapters[code] = adapter
        return adapter

    def supported_codes(self) -> list[str]:
        return sorted(self._builders)


def _electroco(settings: BillerSettings, timeout: float) -> Callable[[], BillerAdapter]:
    return lambda: ElectroCoAdapter(
        settings.electroco_base_url,
        api_version=settings.electroco_api_version,
        timeout=timeout,
        secret=settings.electroco_v2_secret or None,
    )


def _aquaco(settings: BillerSettings, timeout: float) -> Callable[[], BillerAdapter]:
    return lambda: AquaCoAdapter(settings.aquaco_base_url, timeout=timeout)


def _topupnet(settings: BillerSettings, timeout: float) -> Callable[[], BillerAdapter]:
    return lambda: TopUpNetAdapter(
        settings.topupnet_base_url,
        callback_url=settings.topupnet_callback_url,
        timeout=timeout,
    )

# One row per live biller: its code and how to build its adapter.
_LIVE_BILLERS = (
    (ElectroCoAdapter.code, _electroco),
    (AquaCoAdapter.code, _aquaco),
    (TopUpNetAdapter.code, _topupnet),
)

def build_default_factory(
    settings: BillerSettings | None = None,
    timeout: float | None = None,
) -> BillerAdapterFactory:
    """The three live billers, built from configuration.

    The URLs and the API version come from the environment (BillerSettings).
    The biller timeout comes from the business configuration, not from code.
    """
    settings = settings or get_biller_settings()
    if timeout is None:
        timeout = float(get_business_config().payments.biller_timeout_seconds)

    factory = BillerAdapterFactory()
    for code, make_builder in _LIVE_BILLERS:
        factory.register(code, make_builder(settings, timeout))
    return factory
