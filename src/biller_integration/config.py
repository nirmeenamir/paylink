"""Biller settings, read from environment variables (see .env.example).

Business numbers such as the biller timeout live in src/core/config.py
(PaymentSettings.biller_timeout_seconds). This file only holds where each
biller is and which API version to use.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class BillerSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
    )

    electroco_base_url: str = "http://electroco-mock:9001"
    electroco_api_version: str = "v1"
    electroco_v2_secret: str = ""
    aquaco_base_url: str = "http://aquaco-mock:9002"
    topupnet_base_url: str = "http://topupnet-mock:9003"
    topupnet_callback_url: str = "http://app:8000/callbacks/topupnet"


@lru_cache(maxsize=1)
def get_biller_settings() -> BillerSettings:
    return BillerSettings()
