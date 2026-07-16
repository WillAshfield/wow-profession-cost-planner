"""Configuration errors name fields without echoing values."""

from pathlib import Path

import pytest

from app.core.config import Settings, get_settings
from app.exceptions import ConfigurationError


def test_missing_credentials_are_named_safely(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.chdir(tmp_path)
    for variable in (
        "BLIZZARD_CLIENT_ID",
        "BLIZZARD_CLIENT_SECRET",
        "BLIZZARD_REGION",
        "BLIZZARD_LOCALE",
    ):
        monkeypatch.delenv(variable, raising=False)
    get_settings.cache_clear()

    with pytest.raises(ConfigurationError) as captured:
        get_settings()

    message = str(captured.value)
    assert "BLIZZARD_CLIENT_ID" in message
    assert "BLIZZARD_CLIENT_SECRET" in message
    assert "input_value" not in message
    get_settings.cache_clear()


def test_cache_ttl_defaults_to_five_minutes(settings: Settings) -> None:
    assert settings.auction_cache_ttl_seconds == 300
    assert settings.profession_cache_ttl_seconds == 86_400


def test_cache_ttl_can_be_loaded_from_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUCTION_CACHE_TTL_SECONDS", "60")
    settings = Settings(
        _env_file=None,
        blizzard_client_id="fake-client-id",
        blizzard_client_secret="fake-client-secret",
    )

    assert settings.auction_cache_ttl_seconds == 60


def test_profession_cache_ttl_can_be_loaded_from_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PROFESSION_CACHE_TTL_SECONDS", "7200")
    settings = Settings(
        _env_file=None,
        blizzard_client_id="fake-client-id",
        blizzard_client_secret="fake-client-secret",
    )

    assert settings.profession_cache_ttl_seconds == 7200
