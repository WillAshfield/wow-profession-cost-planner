"""Mocked Blizzard static profession and recipe request tests."""

import httpx
import pytest
import respx

from app.clients.blizzard import BlizzardClient
from app.core.config import Settings
from app.exceptions import BlizzardInvalidResponseError, BlizzardTimeoutError, BlizzardUpstreamError

OAUTH_URL = "https://oauth.battle.net/token"
BASE_URL = "https://eu.api.blizzard.com"


@pytest.fixture
def oauth_route() -> respx.Route:
    return respx.post(OAUTH_URL).mock(
        return_value=httpx.Response(200, json={"access_token": "fake-token", "expires_in": 3600})
    )


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize(
    ("method_name", "arguments", "path"),
    [
        ("get_profession_index", (), "/data/wow/profession/index"),
        ("get_profession", (171,), "/data/wow/profession/171"),
        (
            "get_profession_skill_tier",
            (171, 3000),
            "/data/wow/profession/171/skill-tier/3000",
        ),
        ("get_recipe", (42,), "/data/wow/recipe/42"),
    ],
)
async def test_static_request_paths_namespace_locale_and_authorization(
    settings: Settings,
    oauth_route: respx.Route,
    method_name: str,
    arguments: tuple[int, ...],
    path: str,
) -> None:
    route = respx.get(f"{BASE_URL}{path}").mock(return_value=httpx.Response(200, json={"id": 1}))
    async with httpx.AsyncClient() as http_client:
        client = BlizzardClient(settings, http_client=http_client)
        result = await getattr(client, method_name)(*arguments)
    assert result == {"id": 1}
    request = route.calls[0].request
    assert request.url.params["namespace"] == "static-eu"
    assert request.url.params["locale"] == "en_GB"
    assert request.headers["Authorization"] == "Bearer fake-token"
    assert oauth_route.call_count == 1


@pytest.mark.asyncio
@respx.mock
async def test_static_calls_reuse_existing_oauth_token(
    settings: Settings, oauth_route: respx.Route
) -> None:
    respx.get(f"{BASE_URL}/data/wow/profession/index").mock(
        return_value=httpx.Response(200, json={})
    )
    respx.get(f"{BASE_URL}/data/wow/recipe/42").mock(return_value=httpx.Response(200, json={}))
    async with httpx.AsyncClient() as http_client:
        client = BlizzardClient(settings, http_client=http_client)
        await client.get_profession_index()
        await client.get_recipe(42)
    assert oauth_route.call_count == 1


@pytest.mark.asyncio
@respx.mock
async def test_static_invalid_json_is_safely_rejected(
    settings: Settings, oauth_route: respx.Route
) -> None:
    respx.get(f"{BASE_URL}/data/wow/profession/index").mock(
        return_value=httpx.Response(200, content=b"not-json")
    )
    async with httpx.AsyncClient() as http_client:
        client = BlizzardClient(settings, http_client=http_client)
        with pytest.raises(BlizzardInvalidResponseError, match="profession index response"):
            await client.get_profession_index()
    assert oauth_route.call_count == 1


@pytest.mark.asyncio
@respx.mock
async def test_static_timeout_and_upstream_failure_are_sanitized(
    settings: Settings, oauth_route: respx.Route
) -> None:
    request = httpx.Request("GET", f"{BASE_URL}/data/wow/recipe/42")
    route = respx.get(f"{BASE_URL}/data/wow/recipe/42").mock(
        side_effect=httpx.ReadTimeout("raw secret", request=request)
    )
    async with httpx.AsyncClient() as http_client:
        client = BlizzardClient(settings, http_client=http_client)
        with pytest.raises(BlizzardTimeoutError, match="recipe request timed out") as captured:
            await client.get_recipe(42)
        assert "raw secret" not in str(captured.value)
        route.side_effect = None
        route.return_value = httpx.Response(503, json={"secret": "raw upstream"})
        with pytest.raises(BlizzardUpstreamError, match="recipe API request failed") as captured:
            await client.get_recipe(42)
        assert "raw upstream" not in str(captured.value)
    assert oauth_route.call_count == 1
