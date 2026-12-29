"""Shared demand and finite commodity supply across synthetic recipes."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from app.domain.auctions import AuctionSnapshot, PriceLevelPurchase, normalize_commodity_auctions
from app.domain.professions import CraftedQuantity, RecipeDetail, RecipeReagent
from app.domain.recipe_cost import calculate_recipe_cost
from app.domain.shopping_list import ShoppingList, aggregate_requirements, combine_crafts
from app.exceptions import InvalidProfessionDataError

NOW = datetime(2026, 7, 16, 13, tzinfo=UTC)
POTION = RecipeDetail(
    recipe_id=10,
    recipe_name="Potion",
    description=None,
    reagents=(RecipeReagent(1, "Herb", 3),),
    crafted_quantity=CraftedQuantity(value=5),
    region="eu",
    fetched_at=NOW - timedelta(hours=2),
)
FLASK = RecipeDetail(
    recipe_id=20,
    recipe_name="Flask",
    description=None,
    reagents=(RecipeReagent(1, "Herb", 2),),
    crafted_quantity=CraftedQuantity(minimum=2, maximum=4),
    region="eu",
    fetched_at=NOW - timedelta(hours=1),
)
EMPTY = replace(POTION, recipe_id=30, reagents=(), crafted_quantity=None)
ORDER = [(FLASK, 4), (POTION, 2)]


def calculate_shopping_list(
    *, recipes: list[tuple[RecipeDetail, int]], snapshot: AuctionSnapshot | None
) -> ShoppingList:
    return aggregate_requirements(recipes).price(snapshot)


def snapshot(*listings: tuple[int, int, int]) -> AuctionSnapshot:
    return normalize_commodity_auctions(
        [
            {"item": {"id": item_id}, "quantity": quantity, "unit_price": price}
            for item_id, quantity, price in listings
        ],
        region="eu",
        fetched_at=NOW,
    )


def test_shared_reagent_consumes_the_cheapest_level_only_once() -> None:
    market = snapshot((1, 20, 15_000), (1, 8, 10_000))
    result = calculate_shopping_list(recipes=ORDER, snapshot=market)

    assert result == calculate_shopping_list(recipes=ORDER[::-1], snapshot=market)
    assert result.region == "eu"
    assert result.auction_snapshot_fetched_at == NOW
    assert result.availability == "full"
    assert result.known_subtotal_copper == result.total_cost_copper == 170_000
    assert result.formatted_known_subtotal == result.formatted_total_cost == "17g 0s 0c"
    assert [(r.recipe_id, r.crafts) for r in result.recipes] == [(10, 2), (20, 4)]
    for row, detail in zip(result.recipes, (POTION, FLASK), strict=True):
        assert row.recipe_name == detail.recipe_name
        assert row.has_reagents
        assert row.recipe_fetched_at == detail.fetched_at
        assert row.crafted_quantity == detail.crafted_quantity

    (herb,) = result.reagents
    assert (herb.required_quantity, herb.fulfilled_quantity, herb.missing_quantity) == (14, 14, 0)
    assert [
        (c.recipe_id, c.quantity_per_craft, c.required_quantity) for c in herb.contributions
    ] == [(10, 3, 6), (20, 2, 8)]
    assert herb.price_levels_used == (
        PriceLevelPurchase(10_000, 8, 80_000),
        PriceLevelPurchase(15_000, 6, 90_000),
    )


@pytest.mark.parametrize("entries", [[], [(0, 1)], [(True, 1)], [(10, 0)], [(10, 2), (10, -1)]])
def test_invalid_entries_cannot_be_hidden_by_merging_counts(entries: list[tuple[int, int]]) -> None:
    with pytest.raises(ValueError):
        combine_crafts(entries)


def test_one_recipe_matches_single_cost_even_with_large_integer_counts() -> None:
    crafts = 10**20 + 1
    market = snapshot((1, 5 * crafts, 10**15 + 1))
    combined = calculate_shopping_list(recipes=[(POTION, crafts)], snapshot=market)
    single = calculate_recipe_cost(recipe=POTION, crafts=crafts, snapshot=market)

    assert combined.reagents == single.reagents
    assert combined.total_cost_copper == single.total_cost_copper == crafts * 3 * (10**15 + 1)
    assert combined.formatted_total_cost == single.formatted_total_cost


def test_stock_sufficient_for_either_recipe_cannot_fulfill_both() -> None:
    result = calculate_shopping_list(recipes=ORDER, snapshot=snapshot((1, 8, 10_000)))

    (herb,) = result.reagents
    assert result.availability == herb.availability == "partial"
    assert (herb.fulfilled_quantity, herb.missing_quantity) == (8, 6)
    assert herb.price_levels_used == (PriceLevelPurchase(10_000, 8, 80_000),)
    assert result.known_subtotal_copper == herb.known_subtotal_copper == 80_000
    assert result.formatted_known_subtotal == "8g 0s 0c"
    assert result.total_cost_copper is None
    assert result.formatted_total_cost is None


def test_distinct_ids_with_matching_names_keep_separate_stock_in_name_then_id_order() -> None:
    other = replace(FLASK, reagents=(RecipeReagent(3, "acid", 2), RecipeReagent(2, "Herb", 1)))
    market = snapshot((1, 10, 50), (3, 2, 100))
    result = calculate_shopping_list(recipes=[(other, 1), (POTION, 1)], snapshot=market)

    assert [(r.item_id, r.availability) for r in result.reagents] == [
        (3, "full"),
        (1, "full"),
        (2, "unavailable"),
    ]
    assert result.availability == "partial"
    assert result.known_subtotal_copper == 350
    assert result.total_cost_copper is None


@pytest.mark.parametrize(
    ("include_empty", "supply", "availability", "total"),
    [
        (False, 0, "unavailable", None),
        (False, 14, "full", 0),
        (True, 0, "unavailable", None),
        (True, 14, "partial", None),
    ],
)
def test_zero_subtotal_depends_on_supply_and_whether_every_recipe_reports_reagents(
    include_empty: bool, supply: int, availability: str, total: int | None
) -> None:
    recipes = [*ORDER, (EMPTY, 1)] if include_empty else ORDER
    market = snapshot((1, supply, 0)) if supply else snapshot()
    result = calculate_shopping_list(recipes=recipes, snapshot=market)

    assert result.availability == availability
    assert result.known_subtotal_copper == 0
    assert result.total_cost_copper == total
    assert result.reagents[0].missing_quantity == 14 - supply
    if include_empty:
        assert not result.recipes[-1].has_reagents


def test_all_recipes_without_reagents_leave_the_total_unknown() -> None:
    result = calculate_shopping_list(recipes=[(EMPTY, 2)], snapshot=None)

    assert result.availability == "no_reagents"
    assert result.reagents == ()
    assert result.known_subtotal_copper == 0
    assert result.total_cost_copper is None
    assert result.formatted_total_cost is None
    assert result.auction_snapshot_fetched_at is None


def test_conflicting_names_for_a_shared_item_are_rejected() -> None:
    conflicting = replace(FLASK, reagents=(RecipeReagent(1, "Vial", 1),))
    with pytest.raises(InvalidProfessionDataError):
        calculate_shopping_list(recipes=[(POTION, 2), (conflicting, 1)], snapshot=snapshot())


@pytest.mark.parametrize("crafts", [0, -1, True, 1.5])
def test_invalid_craft_count_is_rejected_before_aggregation(crafts: object) -> None:
    with pytest.raises(ValueError):
        calculate_shopping_list(
            recipes=[(POTION, 1), (FLASK, crafts)],  # type: ignore[list-item]
            snapshot=snapshot(),
        )


def test_each_recipe_id_must_have_one_consolidated_craft_count() -> None:
    with pytest.raises(ValueError):
        calculate_shopping_list(recipes=[(POTION, 1), (POTION, 2)], snapshot=snapshot())


@pytest.mark.parametrize(
    ("recipes", "market"),
    [
        ([], None),
        (ORDER, None),
        (ORDER, replace(snapshot(), region="us")),
        ([(POTION, 1), (replace(FLASK, region="us"), 1)], snapshot()),
    ],
)
def test_shopping_list_requires_recipes_and_a_consistent_market_for_their_reagents(
    recipes: list[tuple[RecipeDetail, int]], market: AuctionSnapshot | None
) -> None:
    with pytest.raises(ValueError):
        calculate_shopping_list(recipes=recipes, snapshot=market)
