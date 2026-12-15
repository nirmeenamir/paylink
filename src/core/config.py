"""PayLink business rules and database connection settings."""

from contextvars import ContextVar
from decimal import Decimal
from functools import lru_cache
from itertools import pairwise
from pathlib import Path
from typing import Annotated, Any, ClassVar

from pydantic import BaseModel, ConfigDict, Field, ModelWrapValidatorHandler, model_validator
from pydantic_settings import (
    BaseSettings,
    NoDecode,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    YamlConfigSettingsSource,
)
from sqlalchemy.engine import URL

from src.shared.money import Money

BUSINESS_YAML_PATH = Path.cwd() / "config" / "business.yaml"
EnvMoney = Annotated[Money, NoDecode]

_loading_business_config: ContextVar[bool] = ContextVar(
    "_loading_business_config", default=False
)


class _ConfigModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", validate_default=True)

    _config_path: ClassVar[tuple[str, ...]] = ()

    @model_validator(mode="before")
    @classmethod
    def _load_config_defaults(cls, data: Any) -> Any:
        """Fill omitted fields for legacy calls such as LimitSettings()."""
        if _loading_business_config.get() or not cls._config_path:
            return data
        if not isinstance(data, dict) or cls.model_fields.keys() <= data.keys():
            return data

        section: Any = get_business_config()
        for key in cls._config_path:
            section = getattr(section, key)

        # Preserve validated Money objects and let explicit arguments win.
        return {**dict(section), **data}


class MoneySettings(_ConfigModel):
    _config_path = ("money",)

    currency: str = Field(min_length=1)
    decimal_places: int = Field(ge=0)

    @model_validator(mode="after")
    def _validate_currency(self) -> "MoneySettings":
        if self.currency != Money.CURRENCY:
            raise ValueError(f"currency must be {Money.CURRENCY}")
        return self


class LimitSettings(_ConfigModel):
    _config_path = ("limits",)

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
    _config_path = ("fees", "electricity_water")

    amount: EnvMoney = Field(ge=0)


class PercentageFeeSettings(_ConfigModel):
    _config_path = ("fees", "mobile_topup")

    percentage: Decimal = Field(ge=0, le=1)
    min_fee: EnvMoney = Field(ge=0)


class TieredFeeSettings(_ConfigModel):
    _config_path = ("fees", "internet")

    threshold: EnvMoney = Field(gt=0)
    low_fee: EnvMoney = Field(ge=0)
    high_fee: EnvMoney = Field(ge=0)

    @model_validator(mode="after")
    def _validate_tiers(self) -> "TieredFeeSettings":
        if self.high_fee < self.low_fee:
            raise ValueError("high_fee must be greater than or equal to low_fee")
        return self


class FeeSettings(_ConfigModel):
    _config_path = ("fees",)

    electricity_water: FixedFeeSettings
    mobile_topup: PercentageFeeSettings
    internet: TieredFeeSettings
    promotion_fee: EnvMoney = Field(ge=0)


class CommissionSettings(_ConfigModel):
    _config_path = ("commission",)

    rate: Decimal = Field(ge=0, le=1)


class FraudSettings(_ConfigModel):
    _config_path = ("fraud",)

    velocity_max_payments: int = Field(ge=0)
    velocity_window_seconds: int = Field(gt=0)
    velocity_block_minutes: int = Field(gt=0)


class PaymentSettings(_ConfigModel):
    _config_path = ("payments",)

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
    _config_path = ("notifications",)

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
    """Load required business rules from YAML with PAYLINK_ environment overrides."""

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

    @model_validator(mode="wrap")
    @classmethod
    def _validate_business_config(
        cls, data: Any, handler: ModelWrapValidatorHandler["BusinessConfig"]
    ) -> "BusinessConfig":
        # Nested sections must validate the merged sources directly. Calling
        # get_business_config() here would recurse or hide missing fields.
        token = _loading_business_config.set(True)
        try:
            return handler(data)
        finally:
            _loading_business_config.reset(token)

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        # Highest priority first. Only database settings read .env.
        return init_settings, env_settings, YamlConfigSettingsSource(settings_cls)


@lru_cache(maxsize=1)
def get_business_config() -> BusinessConfig:
    return BusinessConfig()


@lru_cache(maxsize=1)
def get_database_settings() -> DatabaseSettings:
    return DatabaseSettings()
