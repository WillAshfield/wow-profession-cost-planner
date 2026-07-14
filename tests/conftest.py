"""Shared test fixtures using fake credentials only."""

import pytest
from pydantic import SecretStr

from app.core.config import Settings


@pytest.fixture
def settings() -> Settings:
    return Settings(
        _env_file=None,
        blizzard_client_id="fake-client-id",
        blizzard_client_secret=SecretStr("fake-client-secret"),
        blizzard_region="eu",
        blizzard_locale="en_GB",
    )
