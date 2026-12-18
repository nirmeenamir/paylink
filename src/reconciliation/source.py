from __future__ import annotations

from datetime import date
from typing import Protocol

import httpx2 as httpx

from src.biller_integration.config import BillerSettings


class SettlementSource(Protocol):
    async def fetch(self, biller_code: str, day: date) -> str: ...


class HttpSettlementSource:
    def __init__(
        self,
        settings: BillerSettings,
        client: httpx.AsyncClient,
        timeout: float = 15.0,
    ) -> None:
        self._settings = settings
        self._client = client
        self._timeout = timeout
        self._base_urls = {
            "ELECTROCO": settings.electroco_base_url,
            "AQUACO": settings.aquaco_base_url,
            "TOPUPNET": settings.topupnet_base_url,
        }

    async def fetch(self, biller_code: str, day: date) -> str:
        try:
            base_url = self._base_urls[biller_code]
        except KeyError as exc:
            raise ValueError(f"Unsupported biller code: {biller_code}") from exc
        response = await self._client.get(
            f"{base_url.rstrip('/')}/_control/settlement",
            params={"date": day.isoformat()},
            timeout=self._timeout,
        )
        response.raise_for_status()
        return response.text


__all__ = ["HttpSettlementSource", "SettlementSource"]
