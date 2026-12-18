from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class BrokerSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
    )

    rabbitmq_url: str = "amqp://paylink:paylink@rabbitmq:5672/"
    rabbitmq_prefetch_count: int = Field(
        default=1,
        validation_alias="RABBITMQ_PREFETCH_COUNT",
        gt=0,
    )


@lru_cache(maxsize=1)
def get_broker_settings() -> BrokerSettings:
    return BrokerSettings()


__all__ = ["BrokerSettings", "get_broker_settings"]
