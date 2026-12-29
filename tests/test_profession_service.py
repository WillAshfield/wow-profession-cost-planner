"""TTL, concurrency, failure, and membership tests for profession data caching."""

import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest

from app.clients.blizzard import BlizzardClient
from app.exceptions import (
    BlizzardUpstreamError,
    InvalidProfessionDataError,
    RecipeNotInCatalogueError,
)
from app.services.profession_data import ProfessionDataService


class Clock:
    def __init__(self) -> None:
        self.monotonic_now = 0.0
        self.utc_now = datetime(2026, 7, 16, 12, 0, tzinfo=UTC)

    def monotonic(self) -> float:
        return self.monotonic_now

    def utc(self) -> datetime:
        return self.utc_now

    def advance(self, seconds: int) -> None:
        self.monotonic_now += seconds
        self.utc_now += timedelta(seconds=seconds)


def fake_client() -> AsyncMock:
    client = AsyncMock(spec=BlizzardClient)
    client.region = "eu"
    client.get_profession_index.return_value = {"professions": [{"id": 171, "name": "Alchemy"}]}
    client.get_profession.return_value = {
        "id": 171,
        "name": "Alchemy",
        "skill_tiers": [{"id": 3000, "name": "Midnight Alchemy"}],
    }
    client.get_profession_skill_tier.return_value = {
        "id": 3000,
        "name": "Midnight Alchemy",
        "categories": [
            {
                "name": "Potions",
                "recipes": [
                    {"id": 10, "name": "Potion"},
                    {"id": 11, "name": "Flask"},
                ],
            }
        ],
    }
    client.get_recipe.side_effect = lambda recipe_id: {
        "id": recipe_id,
        "name": "Potion" if recipe_id == 10 else "Flask",
        "reagents": [],
    }
    return client


def service(client: AsyncMock, clock: Clock, ttl: int = 10) -> ProfessionDataService:
    return ProfessionDataService(
        client,
        ttl_seconds=ttl,
        monotonic_clock=clock.monotonic,
        utc_clock=clock.utc,
    )


@pytest.mark.asyncio
async def test_catalogue_is_fetched_then_reused_within_ttl_and_refreshes_after_expiry() -> None:
    client = fake_client()
    clock = Clock()
    target = service(client, clock)
    first = await target.get_catalogue()
    clock.advance(9)
    assert await target.get_catalogue() is first
    assert client.get_profession_index.await_count == 1
    clock.advance(1)
    second = await target.get_catalogue()
    assert second is not first
    assert client.get_profession_index.await_count == 2


@pytest.mark.asyncio
async def test_skill_bounds_refresh_with_catalogue_and_invalid_refresh_is_not_served() -> None:
    client = fake_client()
    clock = Clock()
    target = service(client, clock)
    tier = client.get_profession_skill_tier.return_value
    tier.update(minimum_skill_level=2, maximum_skill_level=70)
    first = await target.get_catalogue()
    assert (first.minimum_skill_level, first.maximum_skill_level) == (2, 70)
    tier["maximum_skill_level"] = 1
    assert await target.get_catalogue() is first
    clock.advance(10)
    with pytest.raises(InvalidProfessionDataError):
        await target.get_catalogue()
    assert target.current_catalogue is first
    tier["maximum_skill_level"] = 85
    refreshed = await target.get_catalogue()
    assert refreshed.maximum_skill_level == 85
    assert refreshed.fetched_at == clock.utc()
    assert client.get_profession_skill_tier.await_count == 3
    client.get_recipe.assert_not_awaited()


@pytest.mark.asyncio
async def test_concurrent_catalogue_requests_coalesce_to_one_fetch() -> None:
    client = fake_client()
    started = asyncio.Event()
    release = asyncio.Event()

    async def delayed_index() -> dict[str, object]:
        started.set()
        await release.wait()
        return {"professions": [{"id": 171, "name": "Alchemy"}]}

    client.get_profession_index.side_effect = delayed_index
    target = service(client, Clock())
    first_task = asyncio.create_task(target.get_catalogue())
    await started.wait()
    others = [asyncio.create_task(target.get_catalogue()) for _ in range(3)]
    release.set()
    results = await asyncio.gather(first_task, *others)
    assert all(result is results[0] for result in results)
    assert client.get_profession_index.await_count == 1


@pytest.mark.asyncio
async def test_failed_refresh_keeps_but_does_not_serve_expired_catalogue() -> None:
    client = fake_client()
    clock = Clock()
    target = service(client, clock)
    first = await target.get_catalogue()
    clock.advance(10)
    client.get_profession_index.side_effect = BlizzardUpstreamError("safe failure")
    with pytest.raises(BlizzardUpstreamError):
        await target.get_catalogue()
    assert target.current_catalogue is first
    client.get_profession_index.side_effect = None
    second = await target.get_catalogue()
    assert second is not first


@pytest.mark.asyncio
async def test_recipes_are_cached_individually_and_expire() -> None:
    client = fake_client()
    clock = Clock()
    target = service(client, clock)
    first = await target.get_recipe(10)
    again = await target.get_recipe(10)
    other = await target.get_recipe(11)
    assert first is again
    assert other.recipe_id == 11
    assert client.get_recipe.await_count == 2
    clock.advance(10)
    refreshed = await target.get_recipe(10)
    assert refreshed is not first
    assert client.get_recipe.await_count == 3


@pytest.mark.asyncio
async def test_recipe_outside_catalogue_is_rejected_without_recipe_request() -> None:
    client = fake_client()
    target = service(client, Clock())
    with pytest.raises(RecipeNotInCatalogueError):
        await target.get_recipe(999)
    client.get_recipe.assert_not_awaited()


@pytest.mark.asyncio
async def test_concurrent_same_recipe_requests_coalesce() -> None:
    client = fake_client()
    started = asyncio.Event()
    release = asyncio.Event()

    async def delayed_recipe(recipe_id: int) -> dict[str, object]:
        started.set()
        await release.wait()
        return {"id": recipe_id, "name": "Potion", "reagents": []}

    client.get_recipe.side_effect = delayed_recipe
    target = service(client, Clock())
    first_task = asyncio.create_task(target.get_recipe(10))
    await started.wait()
    second_task = asyncio.create_task(target.get_recipe(10))
    release.set()
    first, second = await asyncio.gather(first_task, second_task)
    assert first is second
    assert client.get_recipe.await_count == 1


@pytest.mark.asyncio
async def test_failed_recipe_refresh_does_not_install_broken_data() -> None:
    client = fake_client()
    clock = Clock()
    target = service(client, clock)
    first = await target.get_recipe(10)
    clock.advance(10)
    client.get_recipe.side_effect = BlizzardUpstreamError("safe failure")
    with pytest.raises(BlizzardUpstreamError):
        await target.get_recipe(10)
    client.get_recipe.side_effect = lambda recipe_id: {
        "id": recipe_id,
        "name": "Potion",
        "reagents": [],
    }
    refreshed = await target.get_recipe(10)
    assert refreshed is not first
    assert client.get_recipe.await_count == 3
