"""Pure recipe pricing against synthetic profession and commodity data."""

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from app.domain.auctions import AuctionSnapshot, PriceLevelPurchase, normalize_commodity_auctions
from app.domain.professions import CraftedQuantity, RecipeDetail, normalize_recipe
from app.domain.recipe_cost import calculate_recipe_cost

RECIPE_TIME = datetime(2026, 7, 16, 12, tzinfo=UTC)
AUCTION_TIME = datetime(2026, 7, 16, 13, tzinfo=UTC)


def recipe(
    *reagents: tuple[int, str, int], crafted_quantity: dict[str, int] | None = None
) -> RecipeDetail:
    document: dict[str, object] = {
        "id": 10,
        "name": "Example Potion",
        "reagents": [
            {"reagent": {"id": item_id, "name": name}, "quantity": quantity}
            for item_id, name, quantity in reagents
        ],
    }
    if crafted_quantity is not None:
        document["crafted_quantity"] = crafted_quantity
    return normalize_recipe(document, expected_recipe_id=10, region="eu", fetched_at=RECIPE_TIME)


def snapshot(*listings: tuple[int, int, int]) -> AuctionSnapshot:
    return normalize_commodity_auctions(
        [
            {"item": {"id": item_id}, "quantity": quantity, "unit_price": price}
            for item_id, quantity, price in listings
        ],
        region="eu",
        fetched_at=AUCTION_TIME,
    )


POTION = recipe((1, "Herb A", 3), (2, "Herb B", 2))
HERB_A_LISTINGS = ((1, 20, 120_000), (1, 5, 100_000))


def test_five_crafts_consume_cheapest_supply_first_and_cost_200_gold() -> None:
    market = snapshot(*HERB_A_LISTINGS, (2, 10, 30_000))
    cost = calculate_recipe_cost(recipe=POTION, crafts=5, snapshot=market)

    assert cost.availability == "full"
    assert cost.known_subtotal_copper == cost.total_cost_copper == 2_000_000
    assert cost.formatted_known_subtotal == cost.formatted_total_cost == "200g 0s 0c"
    assert cost.auction_snapshot_fetched_at == AUCTION_TIME
    assert cost.recipe_fetched_at == RECIPE_TIME
    a, b = cost.reagents
    assert (a.quantity_per_craft, a.required_quantity, a.fulfilled_quantity) == (3, 15, 15)
    assert (b.quantity_per_craft, b.required_quantity, b.fulfilled_quantity) == (2, 10, 10)
    assert a.missing_quantity == b.missing_quantity == 0
    assert a.availability == b.availability == "full"
    assert a.known_subtotal_copper == 1_700_000
    assert b.known_subtotal_copper == 300_000
    assert a.price_levels_used == (
        PriceLevelPurchase(100_000, 5, 500_000),
        PriceLevelPurchase(120_000, 10, 1_200_000),
    )
    assert b.price_levels_used == (PriceLevelPurchase(30_000, 10, 300_000),)


def test_six_missing_herbs_leave_a_subtotal_of_182_gold_and_no_total() -> None:
    market = snapshot(*HERB_A_LISTINGS, (2, 4, 30_000))
    cost = calculate_recipe_cost(recipe=POTION, crafts=5, snapshot=market)

    assert cost.availability == "partial"
    assert cost.known_subtotal_copper == 1_820_000
    assert cost.formatted_known_subtotal == "182g 0s 0c"
    assert cost.total_cost_copper is None
    assert cost.formatted_total_cost is None
    a, b = cost.reagents
    assert (a.availability, a.known_subtotal_copper) == ("full", 1_700_000)
    assert (b.availability, b.known_subtotal_copper) == ("partial", 120_000)
    assert (b.required_quantity, b.fulfilled_quantity, b.missing_quantity) == (10, 4, 6)
    assert b.price_levels_used == (PriceLevelPurchase(30_000, 4, 120_000),)


def test_no_supply_reports_every_required_unit_as_missing() -> None:
    cost = calculate_recipe_cost(recipe=POTION, crafts=5, snapshot=snapshot())

    assert cost.availability == "unavailable"
    assert cost.known_subtotal_copper == 0
    assert cost.formatted_known_subtotal == "0c"
    assert cost.total_cost_copper is None
    assert cost.formatted_total_cost is None
    assert [row.missing_quantity for row in cost.reagents] == [15, 10]
    for row in cost.reagents:
        assert row.availability == "unavailable"
        assert row.fulfilled_quantity == row.known_subtotal_copper == 0
        assert row.price_levels_used == ()


def test_no_reported_reagents_does_not_imply_a_free_craft() -> None:
    cost = calculate_recipe_cost(recipe=recipe(), crafts=1, snapshot=None)

    assert cost.availability == "no_reagents"
    assert cost.reagents == ()
    assert cost.auction_snapshot_fetched_at is None
    assert cost.known_subtotal_copper == 0
    assert cost.formatted_known_subtotal == "0c"
    assert cost.total_cost_copper is None
    assert cost.formatted_total_cost is None


def test_duplicate_rows_share_supply_and_keep_normalized_order() -> None:
    rows = ((1, "Z Herb", 2), (1, "Z Herb", 3), (2, "A Vial", 1))
    market = snapshot((1, 6, 100), (2, 2, 500))
    cost = calculate_recipe_cost(recipe=recipe(*rows), crafts=2, snapshot=market)

    assert cost == calculate_recipe_cost(recipe=recipe(*reversed(rows)), crafts=2, snapshot=market)
    vial, herb = cost.reagents
    assert (vial.item_id, herb.item_id) == (2, 1)
    assert (herb.quantity_per_craft, herb.required_quantity) == (5, 10)
    assert (herb.fulfilled_quantity, herb.missing_quantity) == (6, 4)
    assert herb.price_levels_used == (PriceLevelPurchase(100, 6, 600),)
    assert cost.known_subtotal_copper == 1_600


@pytest.mark.parametrize(
    ("reported", "expected"),
    [
        ({"value": 5}, CraftedQuantity(value=5)),
        ({"minimum": 2, "maximum": 4}, CraftedQuantity(minimum=2, maximum=4)),
        (None, None),
    ],
)
def test_crafted_quantity_is_preserved_without_scaling_reagent_requirements(
    reported: dict[str, int] | None, expected: CraftedQuantity | None
) -> None:
    detail = recipe((1, "Herb", 2), crafted_quantity=reported)
    cost = calculate_recipe_cost(recipe=detail, crafts=3, snapshot=snapshot((1, 6, 2_051)))

    assert cost.crafted_quantity == expected
    assert cost.reagents[0].required_quantity == 6
    assert cost.total_cost_copper == 12_306
    assert cost.reagents[0].formatted_known_subtotal == cost.formatted_total_cost == "1g 23s 6c"


def test_full_and_unavailable_reagents_are_partial_even_with_zero_priced_supply() -> None:
    cost = calculate_recipe_cost(recipe=POTION, crafts=1, snapshot=snapshot((1, 3, 0)))

    assert [row.availability for row in cost.reagents] == ["full", "unavailable"]
    assert cost.availability == "partial"
    assert cost.known_subtotal_copper == 0
    assert cost.total_cost_copper is None


@pytest.mark.parametrize(
    ("supply", "availability", "total"), [(1, "partial", None), (2, "full", 0)]
)
def test_zero_price_supply_counts_toward_fulfillment(
    supply: int, availability: str, total: int | None
) -> None:
    detail = recipe((1, "Herb", 2))
    cost = calculate_recipe_cost(recipe=detail, crafts=1, snapshot=snapshot((1, supply, 0)))

    assert cost.availability == cost.reagents[0].availability == availability
    assert cost.known_subtotal_copper == 0
    assert cost.total_cost_copper == total


def test_large_required_quantity_and_cost_are_exact_integers() -> None:
    large = 10**20 + 1
    detail = recipe((1, "Bulk", large))
    market = snapshot((1, large**2, large))
    cost = calculate_recipe_cost(recipe=detail, crafts=large, snapshot=market)

    assert cost.reagents[0].required_quantity == large**2
    assert cost.known_subtotal_copper == cost.total_cost_copper == large**3
    assert type(cost.total_cost_copper) is int


@pytest.mark.parametrize("crafts", [0, -1, 1.5, True])
def test_invalid_craft_count_is_rejected(crafts: object) -> None:
    with pytest.raises(ValueError):
        calculate_recipe_cost(
            recipe=POTION,
            crafts=crafts,  # type: ignore[arg-type]
            snapshot=snapshot(),
        )


@pytest.mark.parametrize("market", [None, replace(snapshot(), region="us")])
def test_nonempty_recipe_requires_a_snapshot_from_the_same_region(
    market: AuctionSnapshot | None,
) -> None:
    with pytest.raises(ValueError):
        calculate_recipe_cost(recipe=POTION, crafts=1, snapshot=market)
