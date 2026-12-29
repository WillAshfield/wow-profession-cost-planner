"""Coordinate the existing profession and commodity caches for a single recipe."""

from app.domain.recipe_cost import RecipeCost, calculate_recipe_cost
from app.services.auction_cache import AuctionSnapshotCache
from app.services.profession_data import ProfessionDataService


async def get_recipe_cost(
    *,
    recipe_id: int,
    crafts: int,
    profession_service: ProfessionDataService,
    snapshot_cache: AuctionSnapshotCache,
) -> RecipeCost:
    """Validate catalogue membership before fetching any required market data."""

    recipe = await profession_service.get_recipe(recipe_id)
    snapshot = await snapshot_cache.get_snapshot() if recipe.reagents else None
    return calculate_recipe_cost(recipe=recipe, crafts=crafts, snapshot=snapshot)
