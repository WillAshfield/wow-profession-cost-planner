"""Purchase estimates for one normalized recipe and one commodity snapshot."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from app.domain.auctions import (
    AuctionSnapshot,
    PriceLevelPurchase,
    PurchaseAvailability,
    calculate_purchase_quote,
)
from app.domain.currency import format_copper
from app.domain.professions import CraftedQuantity, RecipeDetail, RecipeReagent

RecipeAvailability = Literal[PurchaseAvailability, "no_reagents"]


@dataclass(frozen=True, slots=True)
class ReagentCost:
    item_id: int
    item_name: str
    quantity_per_craft: int
    required_quantity: int
    fulfilled_quantity: int
    missing_quantity: int
    availability: PurchaseAvailability
    known_subtotal_copper: int
    formatted_known_subtotal: str
    price_levels_used: tuple[PriceLevelPurchase, ...]


@dataclass(frozen=True, slots=True)
class RecipeCost:
    recipe_id: int
    recipe_name: str
    region: str
    crafts: int
    crafted_quantity: CraftedQuantity | None
    availability: RecipeAvailability
    reagents: tuple[ReagentCost, ...]
    known_subtotal_copper: int
    formatted_known_subtotal: str
    auction_snapshot_fetched_at: datetime | None
    recipe_fetched_at: datetime

    @property
    def total_cost_copper(self) -> int | None:
        return self.known_subtotal_copper if self.availability == "full" else None

    @property
    def formatted_total_cost(self) -> str | None:
        return self.formatted_known_subtotal if self.availability == "full" else None


def _price_reagent(reagent: RecipeReagent, crafts: int, snapshot: AuctionSnapshot) -> ReagentCost:
    quote = calculate_purchase_quote(
        item_id=reagent.item_id,
        requested_quantity=reagent.quantity * crafts,
        price_levels=snapshot.price_levels_for(reagent.item_id),
        fetched_at=snapshot.fetched_at,
        region=snapshot.region,
    )
    return ReagentCost(
        item_id=quote.item_id,
        item_name=reagent.item_name,
        quantity_per_craft=reagent.quantity,
        required_quantity=quote.requested_quantity,
        fulfilled_quantity=quote.fulfilled_quantity,
        missing_quantity=quote.missing_quantity,
        availability=quote.availability,
        known_subtotal_copper=quote.total_cost_copper,
        formatted_known_subtotal=quote.formatted_total_cost,
        price_levels_used=quote.price_levels_used,
    )


def _availability(reagents: tuple[ReagentCost, ...]) -> RecipeAvailability:
    if not reagents:
        return "no_reagents"
    if all(row.availability == "full" for row in reagents):
        return "full"
    if any(row.fulfilled_quantity for row in reagents):
        return "partial"
    return "unavailable"


def calculate_recipe_cost(
    *,
    recipe: RecipeDetail,
    crafts: int,
    snapshot: AuctionSnapshot | None,
) -> RecipeCost:
    """Price each distinct reagent once, preserving the normalizer's order and output metadata."""

    if type(crafts) is not int or crafts <= 0:
        raise ValueError("crafts must be a positive integer")

    reagents: tuple[ReagentCost, ...] = ()
    if recipe.reagents:
        if snapshot is None or snapshot.region != recipe.region:
            raise ValueError("Reagent pricing requires a snapshot from the recipe's region")
        reagents = tuple(_price_reagent(row, crafts, snapshot) for row in recipe.reagents)

    subtotal = sum(row.known_subtotal_copper for row in reagents)
    return RecipeCost(
        recipe_id=recipe.recipe_id,
        recipe_name=recipe.recipe_name,
        region=recipe.region,
        crafts=crafts,
        crafted_quantity=recipe.crafted_quantity,
        availability=_availability(reagents),
        reagents=reagents,
        known_subtotal_copper=subtotal,
        formatted_known_subtotal=format_copper(subtotal),
        auction_snapshot_fetched_at=snapshot.fetched_at if snapshot and reagents else None,
        recipe_fetched_at=recipe.fetched_at,
    )
