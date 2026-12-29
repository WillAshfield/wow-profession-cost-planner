"""Recipe pricing across the real profession and auction caches with synthetic data."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest

from app.clients.blizzard import BlizzardClient
from app.domain.auctions import calculate_purchase_quote
from app.domain.recipe_cost import RecipeCost
from app.exceptions import (
    BlizzardUpstreamError,
    InvalidProfessionDataError,
    RecipeNotInCatalogueError,
)
from app.services.auction_cache import AuctionSnapshotCache
from app.services.profession_data import ProfessionDataService
from app.services.recipe_cost import get_recipe_cost

START = datetime(2026, 7, 16, 12, 0, tzinfo=UTC)


@pytest.fixture
def client() -> AsyncMock:
    client = AsyncMock(spec=BlizzardClient)
    client.region = "eu"
    client.get_profession_index.return_value = {"professions": [{"id": 1, "name": "Alchemy"}]}
    client.get_profession.return_value = {"skill_tiers": [{"id": 2, "name": "Midnight Alchemy"}]}
    client.get_profession_skill_tier.return_value = {
        "id": 2,
        "name": "Midnight Alchemy",
        "categories": [{"name": "Potions", "recipes": [{"id": 10, "name": "Potion"}]}],
    }
    client.get_recipe.return_value = {
        "id": 10,
        "name": "Potion",
        "reagents": [
            {"reagent": {"id": 20, "name": "Herb A"}, "quantity": 3},
            {"reagent": {"id": 21, "name": "Herb B"}, "quantity": 2},
        ],
    }
    return client


async def price(
    service: ProfessionDataService,
    cache: AuctionSnapshotCache,
    *,
    recipe_id: int = 10,
    crafts: int = 1,
) -> RecipeCost:
    return await get_recipe_cost(
        recipe_id=recipe_id, crafts=crafts, profession_service=service, snapshot_cache=cache
    )


@pytest.mark.asyncio
async def test_one_snapshot_per_calculation_and_reuse_of_both_caches(client: AsyncMock) -> None:
    elapsed = 0

    def utc_now() -> datetime:
        return START + timedelta(seconds=elapsed)

    service = ProfessionDataService(client, monotonic_clock=lambda: elapsed, utc_clock=utc_now)
    loader = AsyncMock(
        return_value=[
            {"item": {"id": 20}, "quantity": 10, "unit_price": 100},
            {"item": {"id": 21}, "quantity": 10, "unit_price": 50},
        ]
    )
    cache = AuctionSnapshotCache(
        loader, region="eu", monotonic_clock=lambda: elapsed, utc_clock=utc_now
    )

    recipe = await service.get_recipe(10)
    elapsed = 5
    fetched_at = utc_now()
    for crafts in (1, 2):
        with (
            patch.object(cache, "get_snapshot", wraps=cache.get_snapshot) as get_snapshot,
            patch(
                "app.domain.recipe_cost.calculate_purchase_quote", wraps=calculate_purchase_quote
            ) as quote,
        ):
            result = await price(service, cache, crafts=crafts)
        get_snapshot.assert_awaited_once_with()
        assert [call.kwargs["fetched_at"] for call in quote.call_args_list] == [
            fetched_at,
            fetched_at,
        ]
        assert result.recipe_fetched_at == recipe.fetched_at == START
        assert result.auction_snapshot_fetched_at == fetched_at
        assert [row.known_subtotal_copper for row in result.reagents] == [
            300 * crafts,
            100 * crafts,
        ]
        assert result.total_cost_copper == 400 * crafts
        elapsed += 1
    loader.assert_awaited_once_with()
    client.get_profession_index.assert_awaited_once_with()
    client.get_recipe.assert_awaited_once_with(10)


@pytest.mark.asyncio
async def test_failed_snapshot_refresh_propagates_and_retries_without_stale_prices(
    client: AsyncMock,
) -> None:
    elapsed = 0
    service = ProfessionDataService(
        client, monotonic_clock=lambda: elapsed, utc_clock=lambda: START
    )
    loader = AsyncMock(
        side_effect=[
            [{"item": {"id": 20}, "quantity": 3, "unit_price": 100}],
            BlizzardUpstreamError("refresh failed"),
            [],
        ]
    )
    cache = AuctionSnapshotCache(
        loader,
        region="eu",
        ttl_seconds=10,
        monotonic_clock=lambda: elapsed,
        utc_clock=lambda: START + timedelta(seconds=elapsed),
    )
    first = await price(service, cache)
    assert first.known_subtotal_copper == 300
    elapsed = 10
    with pytest.raises(BlizzardUpstreamError):
        await price(service, cache)
    refreshed = await price(service, cache)
    assert refreshed.availability == "unavailable"
    assert refreshed.auction_snapshot_fetched_at == START + timedelta(seconds=10)
    assert refreshed.recipe_fetched_at == START
    client.get_recipe.assert_awaited_once_with(10)
    assert loader.await_count == 3


@pytest.mark.asyncio
async def test_unlisted_recipe_skips_detail_and_snapshot(client: AsyncMock) -> None:
    cache = AsyncMock(spec=AuctionSnapshotCache)
    with pytest.raises(RecipeNotInCatalogueError):
        await price(ProfessionDataService(client), cache, recipe_id=99)
    client.get_recipe.assert_not_awaited()
    cache.get_snapshot.assert_not_awaited()


@pytest.mark.asyncio
async def test_invalid_recipe_detail_skips_snapshot(client: AsyncMock) -> None:
    client.get_recipe.return_value["reagents"] = "malformed"
    cache = AsyncMock(spec=AuctionSnapshotCache)
    with pytest.raises(InvalidProfessionDataError):
        await price(ProfessionDataService(client), cache)
    cache.get_snapshot.assert_not_awaited()


@pytest.mark.asyncio
async def test_unreported_reagents_skip_snapshot(client: AsyncMock) -> None:
    del client.get_recipe.return_value["reagents"]
    cache = AsyncMock(spec=AuctionSnapshotCache)
    result = await price(ProfessionDataService(client), cache)
    assert result.availability == "no_reagents"
    assert result.auction_snapshot_fetched_at is None
    assert result.total_cost_copper is None
    cache.get_snapshot.assert_not_awaited()
