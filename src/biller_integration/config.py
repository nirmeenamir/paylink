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
    aquaco_base_url: str = "http://aquaco-mock:9002"

@lru_cache(maxsize=1)
def get_biller_settings() -> BillerSettings:
    return BillerSettings()
