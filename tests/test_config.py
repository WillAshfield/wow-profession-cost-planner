"""Configuration errors name fields without echoing values."""

from pathlib import Path

import pytest

from app.core.config import get_settings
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
