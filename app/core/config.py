"""Secure runtime configuration loaded from environment variables."""

from functools import lru_cache

from pydantic import Field, SecretStr, ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.exceptions import ConfigurationError


class Settings(BaseSettings):
    """Blizzard API settings.

    Pydantic reads the local .env file at runtime. SecretStr prevents the client
    secret from appearing in normal string representations.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
        populate_by_name=True,
    )

    blizzard_client_id: str = Field(
        min_length=1,
        validation_alias="BLIZZARD_CLIENT_ID",
    )
    blizzard_client_secret: SecretStr = Field(
        min_length=1,
        validation_alias="BLIZZARD_CLIENT_SECRET",
    )
    blizzard_region: str = Field(default="eu", validation_alias="BLIZZARD_REGION")
    blizzard_locale: str = Field(default="en_GB", validation_alias="BLIZZARD_LOCALE")
    auction_cache_ttl_seconds: int = Field(
        default=300,
        gt=0,
        validation_alias="AUCTION_CACHE_TTL_SECONDS",
    )
    profession_cache_ttl_seconds: int = Field(
        default=86_400,
        gt=0,
        validation_alias="PROFESSION_CACHE_TTL_SECONDS",
    )

    @field_validator("blizzard_region")
    @classmethod
    def validate_region(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not normalized or not normalized.isalpha():
            raise ValueError("region must contain letters only")
        return normalized

    @field_validator("blizzard_locale")
    @classmethod
    def validate_locale(cls, value: str) -> str:
        normalized = value.strip()
        language, separator, country = normalized.partition("_")
        if separator != "_" or len(language) != 2 or len(country) != 2:
            raise ValueError("locale must use the language_COUNTRY format")
        return f"{language.lower()}_{country.upper()}"


_FIELD_ENV_NAMES = {
    "blizzard_client_id": "BLIZZARD_CLIENT_ID",
    "blizzard_client_secret": "BLIZZARD_CLIENT_SECRET",
    "blizzard_region": "BLIZZARD_REGION",
    "blizzard_locale": "BLIZZARD_LOCALE",
    "auction_cache_ttl_seconds": "AUCTION_CACHE_TTL_SECONDS",
    "profession_cache_ttl_seconds": "PROFESSION_CACHE_TTL_SECONDS",
}
_ERROR_LOC_ENV_NAMES = {
    **_FIELD_ENV_NAMES,
    **{environment_name: environment_name for environment_name in _FIELD_ENV_NAMES.values()},
}


@lru_cache
def get_settings() -> Settings:
    """Load and cache settings without ever echoing their values."""

    try:
        return Settings()  # type: ignore[call-arg]
    except ValidationError as exc:
        missing = sorted(
            _ERROR_LOC_ENV_NAMES[str(error["loc"][0])]
            for error in exc.errors()
            if error["type"] == "missing" and str(error["loc"][0]) in _ERROR_LOC_ENV_NAMES
        )
        if missing:
            names = ", ".join(missing)
            raise ConfigurationError(f"Missing required environment variable(s): {names}") from None

        invalid = sorted(
            {
                _ERROR_LOC_ENV_NAMES[str(error["loc"][0])]
                for error in exc.errors()
                if str(error["loc"][0]) in _ERROR_LOC_ENV_NAMES
            }
        )
        names = ", ".join(invalid) or "unknown setting"
        raise ConfigurationError(f"Invalid configuration for: {names}") from None
