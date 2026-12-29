"""Shared reagent pricing and single-recipe estimates from a commodity snapshot."""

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
from app.domain.professions import CraftedQuantity, RecipeDetail

RecipeAvailability = Literal[PurchaseAvailability, "no_reagents"]


@dataclass(frozen=True, slots=True)
class ReagentContribution:
    recipe_id: int
    quantity_per_craft: int
    crafts: int

    @property
    def required_quantity(self) -> int:
        return self.quantity_per_craft * self.crafts


@dataclass(frozen=True, slots=True)
class ReagentRequirement:
    item_id: int
    item_name: str
    contributions: tuple[ReagentContribution, ...]

    @property
    def required_quantity(self) -> int:
        return sum(row.required_quantity for row in self.contributions)

    @property
    def quantity_per_craft(self) -> int | None:
        """Only a single contributing recipe has an unambiguous per-craft quantity."""

        return self.contributions[0].quantity_per_craft if len(self.contributions) == 1 else None


@dataclass(frozen=True, slots=True)
class ReagentCost(ReagentRequirement):
    fulfilled_quantity: int
    missing_quantity: int
    availability: PurchaseAvailability
    known_subtotal_copper: int
    formatted_known_subtotal: str
    price_levels_used: tuple[PriceLevelPurchase, ...]


@dataclass(frozen=True, slots=True)
class CostEstimate:
    region: str
    availability: RecipeAvailability
    reagents: tuple[ReagentCost, ...]
    auction_snapshot_fetched_at: datetime | None

    @property
    def known_subtotal_copper(self) -> int:
        return sum(row.known_subtotal_copper for row in self.reagents)

    @property
    def formatted_known_subtotal(self) -> str:
        return format_copper(self.known_subtotal_copper)

    @property
    def total_cost_copper(self) -> int | None:
        return self.known_subtotal_copper if self.availability == "full" else None

    @property
    def formatted_total_cost(self) -> str | None:
        return self.formatted_known_subtotal if self.availability == "full" else None


@dataclass(frozen=True, slots=True)
class RecipeCost(CostEstimate):
    recipe_id: int
    recipe_name: str
    crafts: int
    crafted_quantity: CraftedQuantity | None
    recipe_fetched_at: datetime


def _price_reagent(reagent: ReagentRequirement, snapshot: AuctionSnapshot) -> ReagentCost:
    quote = calculate_purchase_quote(
        item_id=reagent.item_id,
        requested_quantity=reagent.required_quantity,
        price_levels=snapshot.price_levels_for(reagent.item_id),
        fetched_at=snapshot.fetched_at,
        region=snapshot.region,
    )
    return ReagentCost(
        item_id=quote.item_id,
        item_name=reagent.item_name,
        contributions=reagent.contributions,
        fulfilled_quantity=quote.fulfilled_quantity,
        missing_quantity=quote.missing_quantity,
        availability=quote.availability,
        known_subtotal_copper=quote.total_cost_copper,
        formatted_known_subtotal=quote.formatted_total_cost,
        price_levels_used=quote.price_levels_used,
    )


def price_reagents(
    requirements: tuple[ReagentRequirement, ...],
    *,
    region: str,
    snapshot: AuctionSnapshot | None,
) -> tuple[ReagentCost, ...]:
    """Quote each already-combined item once using a single matching regional market."""

    if not requirements:
        return ()
    if snapshot is None or snapshot.region != region:
        raise ValueError("Reagent pricing requires a snapshot from the recipe's region")
    return tuple(_price_reagent(row, snapshot) for row in requirements)


def estimate_availability(
    reagents: tuple[ReagentCost, ...], *, all_recipes_report_reagents: bool = True
) -> RecipeAvailability:
    if not reagents:
        return "no_reagents"
    if all_recipes_report_reagents and all(row.availability == "full" for row in reagents):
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

    requirements = tuple(
        ReagentRequirement(
            item_id=row.item_id,
            item_name=row.item_name,
            contributions=(ReagentContribution(recipe.recipe_id, row.quantity, crafts),),
        )
        for row in recipe.reagents
    )
    reagents = price_reagents(requirements, region=recipe.region, snapshot=snapshot)
    return RecipeCost(
        recipe_id=recipe.recipe_id,
        recipe_name=recipe.recipe_name,
        region=recipe.region,
        crafts=crafts,
        crafted_quantity=recipe.crafted_quantity,
        availability=estimate_availability(reagents),
        reagents=reagents,
        auction_snapshot_fetched_at=snapshot.fetched_at if snapshot and reagents else None,
        recipe_fetched_at=recipe.fetched_at,
    )
