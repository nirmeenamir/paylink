from decimal import Decimal
from functools import lru_cache
from itertools import pairwise
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic_settings import (
    BaseSettings,
    NoDecode,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    YamlConfigSettingsSource,
)
from sqlalchemy.engine import URL

from src.shared.money import Money

# business.yaml lives next to this file. Anchored to __file__ so it resolves
# the same way under Docker, pytest, or any working directory.
BUSINESS_YAML_PATH = Path(__file__).parent / "business.yaml"

EnvMoney = Annotated[Money, NoDecode]


class _ConfigModel(BaseModel):
    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        validate_default=True,
    )


class MoneySettings(_ConfigModel):
    currency: str = Field(min_length=1)
    decimal_places: int = Field(ge=0)

    @model_validator(mode="after")
    def _validate_currency(self) -> "MoneySettings":
        if self.currency != Money.CURRENCY:
            raise ValueError(f"currency must be {Money.CURRENCY}")
        return self


class LimitSettings(_ConfigModel):
    basic_daily_limit: EnvMoney = Field(ge=0)
    verified_daily_limit: EnvMoney = Field(ge=0)
    min_payment: EnvMoney = Field(ge=0)
    max_payment: EnvMoney = Field(ge=0)

    @model_validator(mode="after")
    def _validate_bounds(self) -> "LimitSettings":
        if self.min_payment > self.max_payment:
            raise ValueError("min_payment must be less than or equal to max_payment")
        if self.basic_daily_limit > self.verified_daily_limit:
            raise ValueError(
                "basic_daily_limit must be less than or equal to verified_daily_limit"
            )
        return self


class FixedFeeSettings(_ConfigModel):
    amount: EnvMoney = Field(ge=0)


class PercentageFeeSettings(_ConfigModel):
    percentage: Decimal = Field(ge=0, le=1)
    min_fee: EnvMoney = Field(ge=0)


class TieredFeeSettings(_ConfigModel):
    threshold: EnvMoney = Field(gt=0)
    low_fee: EnvMoney = Field(ge=0)
    high_fee: EnvMoney = Field(ge=0)

    @model_validator(mode="after")
    def _validate_tiers(self) -> "TieredFeeSettings":
        if self.high_fee < self.low_fee:
            raise ValueError("high_fee must be greater than or equal to low_fee")
        return self


class FeeSettings(_ConfigModel):
    electricity_water: FixedFeeSettings
    mobile_topup: PercentageFeeSettings
    internet: TieredFeeSettings
    promotion_fee: EnvMoney = Field(ge=0)


class CommissionSettings(_ConfigModel):
    rate: Decimal = Field(ge=0, le=1)


class FraudSettings(_ConfigModel):
    velocity_max_payments: int = Field(ge=0)
    velocity_window_seconds: int = Field(gt=0)
    velocity_block_minutes: int = Field(gt=0)


class PaymentSettings(_ConfigModel):
    biller_timeout_seconds: int = Field(gt=0)
    unknown_requery_attempts: int = Field(gt=0)
    unknown_requery_delays_minutes: tuple[int, ...]

    @model_validator(mode="after")
    def _validate_requery_delays(self) -> "PaymentSettings":
        delays = self.unknown_requery_delays_minutes
        if len(delays) != self.unknown_requery_attempts:
            raise ValueError(
                "unknown_requery_delays_minutes must contain "
                "unknown_requery_attempts values"
            )
        if any(delay < 0 for delay in delays):
            raise ValueError("unknown_requery_delays_minutes must be non-negative")
        if any(later <= earlier for earlier, later in pairwise(delays)):
            raise ValueError(
                "unknown_requery_delays_minutes must be strictly increasing"
            )
        return self


class NotificationSettings(_ConfigModel):
    max_retries: int = Field(ge=0)


class DatabaseSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
        validate_default=True,
    )

    postgres_db: str
    postgres_user: str
    postgres_password: str
    postgres_host: str = "db"
    postgres_port: int = 5432

    @property
    def database_url(self) -> URL:
        return URL.create(
            drivername="postgresql+asyncpg",
            username=self.postgres_user,
            password=self.postgres_password,
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )


class BusinessConfig(BaseSettings):
    """Business rules. Values come from business.yaml (the source of truth).

    Environment variables with the PAYLINK_ prefix override the YAML, e.g.
    PAYLINK_LIMITS__MAX_PAYMENT=8000. Every section is required, so a missing
    key or a typo fails at startup instead of silently using a hidden default.
    """

    model_config = SettingsConfigDict(
        env_prefix="PAYLINK_",
        env_nested_delimiter="__",
        yaml_file=BUSINESS_YAML_PATH,
        yaml_file_encoding="utf-8",
        extra="forbid",
        frozen=True,
        validate_default=True,
    )

    money: MoneySettings
    limits: LimitSettings
    fees: FeeSettings
    commission: CommissionSettings
    fraud: FraudSettings
    payments: PaymentSettings
    notifications: NotificationSettings

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        # Earlier = higher priority: init args > env vars > YAML.
        # dotenv and secrets files are intentionally left out.
        return (
            init_settings,
            env_settings,
            YamlConfigSettingsSource(settings_cls),
        )


@lru_cache(maxsize=1)
def get_business_config() -> BusinessConfig:
    return BusinessConfig()


@lru_cache(maxsize=1)
def get_database_settings() -> DatabaseSettings:
    return DatabaseSettings()
