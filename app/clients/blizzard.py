"""Asynchronous, credential-safe client for Blizzard's Game Data API."""

import time
from collections.abc import Callable
from types import TracebackType

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError

from app.core.config import Settings
from app.exceptions import (
    BlizzardAuthenticationError,
    BlizzardInvalidResponseError,
    BlizzardTimeoutError,
    BlizzardUpstreamError,
)

OAUTH_URL = "https://oauth.battle.net/token"
COMMODITY_AUCTIONS_PATH = "/data/wow/auctions/commodities"


class _OAuthTokenResponse(BaseModel):
    model_config = ConfigDict(strict=True, extra="ignore")

    access_token: SecretStr
    expires_in: int = Field(gt=0)


class CommodityItem(BaseModel):
    """The item identifier required from a commodity auction row."""

    model_config = ConfigDict(strict=True, extra="ignore")

    id: int


class CommodityAuction(BaseModel):
    """The price-bearing fields used by future planner milestones."""

    model_config = ConfigDict(strict=True, extra="ignore")

    id: int
    item: CommodityItem
    quantity: int
    unit_price: int = Field(ge=0)
    time_left: str


class CommodityAuctionsResponse(BaseModel):
    """Validated commodity auction collection."""

    model_config = ConfigDict(strict=True, extra="ignore")

    auctions: list[CommodityAuction]


class BlizzardClient:
    """Fetch OAuth tokens and EU-region commodity auctions asynchronously."""

    def __init__(
        self,
        settings: Settings,
        http_client: httpx.AsyncClient | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._settings = settings
        self._clock = clock
        self._http_client = http_client or httpx.AsyncClient(
            timeout=httpx.Timeout(connect=5.0, read=30.0, write=10.0, pool=5.0)
        )
        self._owns_http_client = http_client is None
        self._access_token: SecretStr | None = None
        self._refresh_at = 0.0

    @property
    def region(self) -> str:
        return self._settings.blizzard_region

    async def __aenter__(self) -> "BlizzardClient":
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        if self._owns_http_client:
            await self._http_client.aclose()

    async def get_access_token(self) -> str:
        """Return a cached token, refreshing shortly before it expires."""

        if self._access_token is not None and self._clock() < self._refresh_at:
            return self._access_token.get_secret_value()

        try:
            response = await self._http_client.post(
                OAUTH_URL,
                data={"grant_type": "client_credentials"},
                auth=httpx.BasicAuth(
                    self._settings.blizzard_client_id,
                    self._settings.blizzard_client_secret.get_secret_value(),
                ),
            )
        except httpx.TimeoutException:
            raise BlizzardTimeoutError("Blizzard authentication timed out.") from None
        except httpx.RequestError:
            raise BlizzardUpstreamError("Blizzard authentication is unavailable.") from None

        if not response.is_success:
            raise BlizzardAuthenticationError("Blizzard authentication failed.")

        try:
            token_data = _OAuthTokenResponse.model_validate(response.json())
        except (ValueError, ValidationError):
            raise BlizzardInvalidResponseError(
                "Blizzard returned an invalid authentication response."
            ) from None

        lifetime = token_data.expires_in
        refresh_buffer = min(60.0, max(1.0, lifetime * 0.1))
        self._access_token = token_data.access_token
        self._refresh_at = self._clock() + lifetime - refresh_buffer
        return token_data.access_token.get_secret_value()

    async def get_commodity_auctions(self) -> CommodityAuctionsResponse:
        """Fetch and validate regional commodity auctions."""

        token = await self.get_access_token()
        url = f"https://{self._settings.blizzard_region}.api.blizzard.com{COMMODITY_AUCTIONS_PATH}"
        try:
            response = await self._http_client.get(
                url,
                params={
                    "namespace": f"dynamic-{self._settings.blizzard_region}",
                    "locale": self._settings.blizzard_locale,
                },
                headers={"Authorization": f"Bearer {token}"},
            )
        except httpx.TimeoutException:
            raise BlizzardTimeoutError("The Blizzard auction request timed out.") from None
        except httpx.RequestError:
            raise BlizzardUpstreamError("The Blizzard auction API is unavailable.") from None

        if not response.is_success:
            raise BlizzardUpstreamError("The Blizzard auction API request failed.")

        try:
            return CommodityAuctionsResponse.model_validate(response.json())
        except (ValueError, ValidationError):
            raise BlizzardInvalidResponseError(
                "Blizzard returned an invalid commodity auction response."
            ) from None
