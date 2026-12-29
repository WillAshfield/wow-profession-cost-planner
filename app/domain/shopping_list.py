"""Aggregate recipe requirements before consuming any shared commodity supply."""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime

from app.domain.auctions import AuctionSnapshot
from app.domain.professions import CraftedQuantity, RecipeDetail
from app.domain.recipe_cost import (
    CostEstimate,
    ReagentContribution,
    ReagentRequirement,
    estimate_availability,
    price_reagents,
)
from app.exceptions import InvalidProfessionDataError


@dataclass(frozen=True, slots=True)
class ShoppingListRecipe:
    recipe_id: int
    recipe_name: str
    crafts: int
    crafted_quantity: CraftedQuantity | None
    has_reagents: bool
    recipe_fetched_at: datetime


@dataclass(frozen=True, slots=True)
class ShoppingList(CostEstimate):
    recipes: tuple[ShoppingListRecipe, ...]


@dataclass(frozen=True, slots=True)
class ShoppingListRequirements:
    region: str
    recipes: tuple[ShoppingListRecipe, ...]
    reagents: tuple[ReagentRequirement, ...]

    def price(self, snapshot: AuctionSnapshot | None) -> ShoppingList:
        reagents = price_reagents(self.reagents, region=self.region, snapshot=snapshot)
        return ShoppingList(
            region=self.region,
            recipes=self.recipes,
            reagents=reagents,
            availability=estimate_availability(
                reagents, all_recipes_report_reagents=all(row.has_reagents for row in self.recipes)
            ),
            auction_snapshot_fetched_at=snapshot.fetched_at if snapshot and reagents else None,
        )


def combine_crafts(recipes: Iterable[tuple[int, int]]) -> dict[int, int]:
    """Sum repeated recipe selections before requesting details."""

    counts: dict[int, int] = {}
    for recipe_id, crafts in recipes:
        if type(recipe_id) is not int or recipe_id <= 0:
            raise ValueError("recipe_id must be a positive integer")
        if type(crafts) is not int or crafts <= 0:
            raise ValueError("crafts must be a positive integer")
        counts[recipe_id] = counts.get(recipe_id, 0) + crafts
    if not counts:
        raise ValueError("A shopping list requires at least one recipe")
    return counts


def aggregate_requirements(
    recipes: Sequence[tuple[RecipeDetail, int]],
) -> ShoppingListRequirements:
    """Group contributions by item ID using one normalized detail per selected recipe."""

    if not recipes:
        raise ValueError("A shopping list requires at least one recipe")
    region = recipes[0][0].region
    selections: dict[int, ShoppingListRecipe] = {}
    names: dict[int, str] = {}
    contributions: dict[int, list[ReagentContribution]] = defaultdict(list)
    for recipe, crafts in sorted(recipes, key=lambda pair: pair[0].recipe_id):
        if recipe.region != region:
            raise ValueError("All recipes must belong to the same region")
        if recipe.recipe_id in selections:
            raise ValueError("Combine craft counts before aggregating recipe details")
        if type(crafts) is not int or crafts <= 0:
            raise ValueError("crafts must be a positive integer")
        selections[recipe.recipe_id] = ShoppingListRecipe(
            recipe_id=recipe.recipe_id,
            recipe_name=recipe.recipe_name,
            crafts=crafts,
            crafted_quantity=recipe.crafted_quantity,
            has_reagents=bool(recipe.reagents),
            recipe_fetched_at=recipe.fetched_at,
        )
        for row in recipe.reagents:
            name = names.setdefault(row.item_id, row.item_name)
            if name.strip().casefold() != row.item_name.strip().casefold():
                raise InvalidProfessionDataError(
                    "Blizzard returned conflicting names for one reagent ID."
                )
            contributions[row.item_id].append(
                ReagentContribution(recipe.recipe_id, row.quantity, crafts)
            )

    return ShoppingListRequirements(
        region=region,
        recipes=tuple(selections.values()),
        reagents=tuple(
            ReagentRequirement(item_id, names[item_id], tuple(contributions[item_id]))
            for item_id in sorted(names, key=lambda key: (names[key].strip().casefold(), key))
        ),
    )
