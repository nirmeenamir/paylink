from __future__ import annotations

import pytest
from pydantic import ValidationError

from src.notifications.config import SenderSettings, get_sender_settings

pytestmark = pytest.mark.unit


def test_sender_settings_use_default_url_when_missing(monkeypatch):
    monkeypatch.delenv("SMS_BASE_URL", raising=False)
    settings = SenderSettings(_env_file=None)

    assert settings.sms_base_url == "http://sms-mock:9004"


def test_sender_settings_use_custom_url(monkeypatch):
    monkeypatch.setenv("SMS_BASE_URL", "https://sms.example")
    settings = SenderSettings(_env_file=None)

    assert settings.sms_base_url == "https://sms.example"


def test_sender_settings_strip_trailing_slash(monkeypatch):
    monkeypatch.setenv("SMS_BASE_URL", "https://sms.example/")
    settings = SenderSettings(_env_file=None)

    assert settings.sms_base_url == "https://sms.example"


def test_sender_settings_default_timeout_is_five_seconds(monkeypatch):
    monkeypatch.delenv("SMS_TIMEOUT_SECONDS", raising=False)
    settings = SenderSettings(_env_file=None)

    assert settings.sms_timeout_seconds == 5.0


def test_sender_settings_read_timeout_from_environment(monkeypatch):
    monkeypatch.setenv("SMS_TIMEOUT_SECONDS", "8.5")
    settings = SenderSettings(_env_file=None)

    assert settings.sms_timeout_seconds == 8.5


def test_sender_settings_are_frozen():
    settings = SenderSettings(_env_file=None)

    with pytest.raises(ValidationError):
        settings.sms_timeout_seconds = 10.0


def test_get_sender_settings_returns_cached_object(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("SMS_BASE_URL", raising=False)
    monkeypatch.delenv("SMS_TIMEOUT_SECONDS", raising=False)
    get_sender_settings.cache_clear()

    try:
        first = get_sender_settings()
        second = get_sender_settings()
        assert first is second
    finally:
        get_sender_settings.cache_clear()
