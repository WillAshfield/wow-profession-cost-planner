"""Mocked tests for every Blizzard HTTP interaction."""

import traceback

import httpx
import pytest
import respx

from app.clients.blizzard import BlizzardClient
from app.core.config import Settings
from app.exceptions import (
    BlizzardAuthenticationError,
    BlizzardInvalidResponseError,
    BlizzardTimeoutError,
)

OAUTH_URL = "https://oauth.battle.net/token"
AUCTIONS_URL = "https://eu.api.blizzard.com/data/wow/auctions/commodities"


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.mark.asyncio
@respx.mock
async def test_successful_oauth_authentication(settings: Settings, clock: Clock) -> None:
    route = respx.post(OAUTH_URL).mock(
        return_value=httpx.Response(200, json={"access_token": "fake-token", "expires_in": 3600})
    )
    async with httpx.AsyncClient() as http_client:
        client = BlizzardClient(settings, http_client=http_client, clock=clock)
        token = await client.get_access_token()

    assert token == "fake-token"
    assert route.call_count == 1
    request = route.calls[0].request
    assert request.headers["Authorization"].startswith("Basic ")
    assert request.content == b"grant_type=client_credentials"


@pytest.mark.asyncio
@respx.mock
async def test_token_is_reused_before_expiry(settings: Settings, clock: Clock) -> None:
    route = respx.post(OAUTH_URL).mock(
        return_value=httpx.Response(200, json={"access_token": "fake-token", "expires_in": 100})
    )
    async with httpx.AsyncClient() as http_client:
        client = BlizzardClient(settings, http_client=http_client, clock=clock)
        first = await client.get_access_token()
        clock.now = 89
        second = await client.get_access_token()

    assert first == second == "fake-token"
    assert route.call_count == 1


@pytest.mark.asyncio
@respx.mock
async def test_token_refreshes_inside_expiry_buffer(settings: Settings, clock: Clock) -> None:
    route = respx.post(OAUTH_URL).mock(
        side_effect=[
            httpx.Response(200, json={"access_token": "first-token", "expires_in": 100}),
            httpx.Response(200, json={"access_token": "second-token", "expires_in": 100}),
        ]
    )
    async with httpx.AsyncClient() as http_client:
        client = BlizzardClient(settings, http_client=http_client, clock=clock)
        first = await client.get_access_token()
        clock.now = 90
        second = await client.get_access_token()

    assert first == "first-token"
    assert second == "second-token"
    assert route.call_count == 2


@pytest.mark.asyncio
@respx.mock
async def test_authentication_failure_is_sanitized(
    settings: Settings,
    clock: Clock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    respx.post(OAUTH_URL).mock(return_value=httpx.Response(401, json={"error": "upstream details"}))
    async with httpx.AsyncClient() as http_client:
        client = BlizzardClient(settings, http_client=http_client, clock=clock)
        with pytest.raises(BlizzardAuthenticationError) as captured:
            await client.get_access_token()

    combined_output = f"{captured.value} {caplog.text}"
    assert "fake-client-secret" not in combined_output
    assert "fake-token" not in combined_output
    assert "upstream details" not in combined_output


@pytest.mark.asyncio
@respx.mock
async def test_timeout_is_wrapped(settings: Settings, clock: Clock) -> None:
    request = httpx.Request("POST", OAUTH_URL)
    respx.post(OAUTH_URL).mock(
        side_effect=httpx.ReadTimeout("secret upstream text", request=request)
    )
    async with httpx.AsyncClient() as http_client:
        client = BlizzardClient(settings, http_client=http_client, clock=clock)
        with pytest.raises(BlizzardTimeoutError, match="authentication timed out") as captured:
            await client.get_access_token()

    rendered_exception = "".join(
        traceback.format_exception(
            type(captured.value), captured.value, captured.value.__traceback__
        )
    )
    assert "secret upstream text" not in rendered_exception


@pytest.mark.asyncio
@respx.mock
async def test_malformed_oauth_response_is_rejected(settings: Settings, clock: Clock) -> None:
    respx.post(OAUTH_URL).mock(return_value=httpx.Response(200, json={"expires_in": 3600}))
    async with httpx.AsyncClient() as http_client:
        client = BlizzardClient(settings, http_client=http_client, clock=clock)
        with pytest.raises(BlizzardInvalidResponseError, match="authentication response"):
            await client.get_access_token()


@pytest.mark.asyncio
@respx.mock
async def test_successful_commodity_auction_retrieval(
    settings: Settings,
    clock: Clock,
) -> None:
    respx.post(OAUTH_URL).mock(
        return_value=httpx.Response(200, json={"access_token": "fake-token", "expires_in": 3600})
    )
    auction_route = respx.get(AUCTIONS_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "auctions": [
                    {
                        "id": 1,
                        "item": {"id": 190311},
                        "quantity": 20,
                        "unit_price": 12345,
                        "time_left": "LONG",
                    }
                ]
            },
        )
    )
    async with httpx.AsyncClient() as http_client:
        client = BlizzardClient(settings, http_client=http_client, clock=clock)
        result = await client.get_commodity_auctions()

    assert isinstance(result.auctions[0], dict)
    assert result.auctions[0]["unit_price"] == 12345
    assert isinstance(result.auctions[0]["unit_price"], int)
    request = auction_route.calls[0].request
    assert request.url.params["namespace"] == "dynamic-eu"
    assert request.url.params["locale"] == "en_GB"
    assert request.headers["Authorization"] == "Bearer fake-token"


@pytest.mark.asyncio
@respx.mock
async def test_individual_malformed_record_is_left_for_normalizer(
    settings: Settings, clock: Clock
) -> None:
    respx.post(OAUTH_URL).mock(
        return_value=httpx.Response(200, json={"access_token": "fake-token", "expires_in": 3600})
    )
    respx.get(AUCTIONS_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "auctions": [
                    {
                        "id": 1,
                        "item": {"id": 190311},
                        "quantity": 20,
                        "unit_price": 12.5,
                        "time_left": "LONG",
                    }
                ]
            },
        )
    )
    async with httpx.AsyncClient() as http_client:
        client = BlizzardClient(settings, http_client=http_client, clock=clock)
        result = await client.get_commodity_auctions()

    assert result.auctions[0]["unit_price"] == 12.5


@pytest.mark.asyncio
@respx.mock
async def test_non_collection_auction_response_is_rejected(
    settings: Settings, clock: Clock
) -> None:
    respx.post(OAUTH_URL).mock(
        return_value=httpx.Response(200, json={"access_token": "fake-token", "expires_in": 3600})
    )
    respx.get(AUCTIONS_URL).mock(return_value=httpx.Response(200, json={"auctions": {}}))
    async with httpx.AsyncClient() as http_client:
        client = BlizzardClient(settings, http_client=http_client, clock=clock)
        with pytest.raises(BlizzardInvalidResponseError, match="commodity auction response"):
            await client.get_commodity_auctions()
