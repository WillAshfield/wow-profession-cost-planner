"""Shopping list orchestration using the real caches and synthetic Blizzard data."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest

from app.clients.blizzard import BlizzardClient
from app.exceptions import (
    BlizzardUpstreamError,
    InvalidProfessionDataError,
    RecipeNotInCatalogueError,
)
from app.services.auction_cache import AuctionSnapshotCache
from app.services.profession_data import ProfessionDataService
from app.services.shopping_list import get_shopping_list

START = datetime(2026, 7, 16, 12, tzinfo=UTC)
NAMES = {10: "Potion", 11: "Flask", 12: "Study"}


def recipe(recipe_id: int) -> dict[str, object]:
    document = {"id": recipe_id, "name": NAMES[recipe_id]}
    if recipe_id != 12:
        document["reagents"] = [
            {"reagent": {"id": 20, "name": "Herb"}, "quantity": 2 if recipe_id == 10 else 3}
        ]
    return document


@pytest.fixture
def client() -> AsyncMock:
    client = AsyncMock(spec=BlizzardClient)
    client.region = "eu"
    client.get_profession_index.return_value = {"professions": [{"id": 1, "name": "Alchemy"}]}
    client.get_profession.return_value = {"skill_tiers": [{"id": 2, "name": "Midnight Alchemy"}]}
    references = [{"id": key, "name": name} for key, name in NAMES.items()]
    client.get_profession_skill_tier.return_value = {
        "id": 2,
        "name": "Midnight Alchemy",
        "categories": [{"name": "Basics", "recipes": references}],
    }
    client.get_recipe.side_effect = recipe
    return client


@pytest.fixture
def service(client: AsyncMock) -> ProfessionDataService:
    return ProfessionDataService(client, monotonic_clock=lambda: 0, utc_clock=lambda: START)


@pytest.mark.asyncio
async def test_unique_details_and_one_snapshot_per_list_reuse_caches(
    service: ProfessionDataService, client: AsyncMock
) -> None:
    fetched_at = START + timedelta(seconds=10)
    loader = AsyncMock(
        return_value=[
            {"item": {"id": 20}, "quantity": 5, "unit_price": 10},
            {"item": {"id": 20}, "quantity": 6, "unit_price": 20},
        ]
    )
    cache = AuctionSnapshotCache(
        loader, region="eu", monotonic_clock=lambda: 10, utc_clock=lambda: fetched_at
    )
    for entries in ([(11, 2), (10, 1), (11, 1)], [(10, 1), (11, 3)]):
        with (
            patch.object(service, "get_recipe", wraps=service.get_recipe) as get_recipe,
            patch.object(cache, "get_snapshot", wraps=cache.get_snapshot) as get_snapshot,
        ):
            result = await get_shopping_list(
                recipes=iter(entries), profession_service=service, snapshot_cache=cache
            )
        assert get_recipe.await_count == 2
        get_snapshot.assert_awaited_once_with()
        assert [(r.recipe_id, r.crafts) for r in result.recipes] == [(10, 1), (11, 3)]
        assert all(r.recipe_fetched_at == START for r in result.recipes)
        assert result.auction_snapshot_fetched_at == fetched_at
        assert [(r.item_id, r.required_quantity) for r in result.reagents] == [(20, 11)]
        assert result.total_cost_copper == 170
    client.get_profession_index.assert_awaited_once_with()
    assert client.get_recipe.await_count == 2
    loader.assert_awaited_once_with()


@pytest.mark.asyncio
async def test_unknown_id_rejects_entire_list_before_any_details_or_auctions(
    service: ProfessionDataService, client: AsyncMock
) -> None:
    cache = AsyncMock(spec=AuctionSnapshotCache)
    with pytest.raises(RecipeNotInCatalogueError):
        await get_shopping_list(
            recipes=[(10, 1), (99, 1)], profession_service=service, snapshot_cache=cache
        )
    client.get_recipe.assert_not_awaited()
    cache.get_snapshot.assert_not_awaited()


@pytest.mark.asyncio
async def test_later_detail_failure_aborts_before_loading_auctions(
    service: ProfessionDataService, client: AsyncMock
) -> None:
    client.get_recipe.side_effect = [recipe(10), BlizzardUpstreamError("detail unavailable")]
    cache = AsyncMock(spec=AuctionSnapshotCache)
    with pytest.raises(BlizzardUpstreamError):
        await get_shopping_list(
            recipes=[(10, 1), (11, 1)], profession_service=service, snapshot_cache=cache
        )
    assert client.get_recipe.await_count == 2
    cache.get_snapshot.assert_not_awaited()


@pytest.mark.asyncio
async def test_conflicting_reagent_names_fail_before_market_download(
    service: ProfessionDataService, client: AsyncMock
) -> None:
    conflicting = recipe(11)
    conflicting["reagents"] = [{"reagent": {"id": 20, "name": "Other"}, "quantity": 3}]
    client.get_recipe.side_effect = [recipe(10), conflicting]
    cache = AsyncMock(spec=AuctionSnapshotCache)
    with pytest.raises(InvalidProfessionDataError):
        await get_shopping_list(
            recipes=[(10, 1), (11, 1)], profession_service=service, snapshot_cache=cache
        )
    cache.get_snapshot.assert_not_awaited()


@pytest.mark.asyncio
async def test_only_empty_recipes_skip_auctions(service: ProfessionDataService) -> None:
    cache = AsyncMock(spec=AuctionSnapshotCache)
    result = await get_shopping_list(
        recipes=[(12, 2)], profession_service=service, snapshot_cache=cache
    )
    cache.get_snapshot.assert_not_awaited()
    assert result.availability == "no_reagents"
    assert result.total_cost_copper is None
    assert result.auction_snapshot_fetched_at is None


@pytest.mark.asyncio
async def test_mixed_empty_recipe_and_failed_refresh_never_produce_a_complete_total(
    service: ProfessionDataService,
) -> None:
    elapsed = 0
    loader = AsyncMock(
        side_effect=[
            [{"item": {"id": 20}, "quantity": 2, "unit_price": 10}],
            BlizzardUpstreamError("refresh failed"),
        ]
    )
    cache = AuctionSnapshotCache(
        loader,
        region="eu",
        ttl_seconds=10,
        monotonic_clock=lambda: elapsed,
        utc_clock=lambda: START + timedelta(seconds=elapsed),
    )
    entries = [(12, 1), (10, 1)]
    result = await get_shopping_list(
        recipes=entries, profession_service=service, snapshot_cache=cache
    )
    assert [r.has_reagents for r in result.recipes] == [True, False]
    assert result.availability == "partial"
    assert result.known_subtotal_copper == 20
    assert result.total_cost_copper is None
    elapsed = 10
    with pytest.raises(BlizzardUpstreamError):
        await get_shopping_list(recipes=entries, profession_service=service, snapshot_cache=cache)
    assert loader.await_count == 2
