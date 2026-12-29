"""Build one shopping list using the existing catalogue, recipe and auction caches."""

from collections.abc import Iterable

from app.domain.shopping_list import ShoppingList, aggregate_requirements, combine_crafts
from app.exceptions import RecipeNotInCatalogueError
from app.services.auction_cache import AuctionSnapshotCache
from app.services.profession_data import ProfessionDataService


async def get_shopping_list(
    *,
    recipes: Iterable[tuple[int, int]],
    profession_service: ProfessionDataService,
    snapshot_cache: AuctionSnapshotCache,
) -> ShoppingList:
    """Validate the whole selection before loading details or requesting the market."""

    counts = combine_crafts(recipes)
    catalogue = await profession_service.get_catalogue()
    if not counts.keys() <= catalogue.recipe_ids:
        raise RecipeNotInCatalogueError(
            "A selected recipe is outside the Midnight Alchemy catalogue."
        )

    details = [
        (await profession_service.get_recipe(recipe_id), crafts)
        for recipe_id, crafts in counts.items()
    ]
    requirements = aggregate_requirements(details)
    snapshot = await snapshot_cache.get_snapshot() if requirements.reagents else None
    return requirements.price(snapshot)
