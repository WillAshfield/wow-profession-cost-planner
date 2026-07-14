"""Pure tests for auction normalization and quantity-aware pricing."""

from dataclasses import asdict
from datetime import UTC, datetime

import pytest

from app.domain.auctions import (
    AuctionPriceLevel,
    calculate_purchase_quote,
    normalize_commodity_auctions,
)

FETCHED_AT = datetime(2026, 7, 14, 20, 0, tzinfo=UTC)


def auction(item_id: object, quantity: object, unit_price: object) -> dict[str, object]:
    return {"item": {"id": item_id}, "quantity": quantity, "unit_price": unit_price}


def test_normalization_groups_items_combines_prices_and_sorts_levels() -> None:
    snapshot = normalize_commodity_auctions(
        [
            auction(2, 4, 500),
            auction(1, 3, 200),
            auction(1, 5, 100),
            auction(1, 7, 200),
            auction(2, 6, 400),
        ],
        fetched_at=FETCHED_AT,
        region="eu",
    )

    assert snapshot.raw_auction_count == 5
    assert snapshot.skipped_record_count == 0
    assert snapshot.unique_item_count == 2
    assert snapshot.price_levels_for(1) == (
        AuctionPriceLevel(unit_price_copper=100, total_quantity=5, listing_count=1),
        AuctionPriceLevel(unit_price_copper=200, total_quantity=10, listing_count=2),
    )
    assert [level.unit_price_copper for level in snapshot.price_levels_for(2)] == [400, 500]


def test_empty_collection_creates_empty_snapshot() -> None:
    snapshot = normalize_commodity_auctions([], fetched_at=FETCHED_AT, region="eu")

    assert snapshot.raw_auction_count == 0
    assert snapshot.skipped_record_count == 0
    assert snapshot.unique_item_count == 0
    assert snapshot.price_levels_for(123) == ()


def test_malformed_records_are_skipped_without_losing_valid_records() -> None:
    records: list[object] = [
        auction(1, 2, 0),
        {"quantity": 1, "unit_price": 1},
        {"item": {}, "quantity": 1, "unit_price": 1},
        {"item": {"id": 2}, "unit_price": 1},
        {"item": {"id": 2}, "quantity": 1},
        auction(2, 0, 1),
        auction(2, -1, 1),
        auction(2, 1, -1),
        auction(0, 1, 1),
        auction(True, 1, 1),
        auction(2, 1.5, 1),
        auction(2, 1, 1.5),
        "not-a-record",
    ]

    snapshot = normalize_commodity_auctions(records, fetched_at=FETCHED_AT, region="eu")

    assert snapshot.raw_auction_count == 13
    assert snapshot.skipped_record_count == 12
    assert snapshot.unique_item_count == 1
    assert snapshot.price_levels_for(1)[0].unit_price_copper == 0


def test_normalization_preserves_large_integer_values() -> None:
    large_quantity = 10**18
    large_price = 10**20
    snapshot = normalize_commodity_auctions(
        [auction(999, large_quantity, large_price), auction(999, large_quantity, large_price)],
        fetched_at=FETCHED_AT,
        region="eu",
    )

    assert snapshot.price_levels_for(999) == (
        AuctionPriceLevel(
            unit_price_copper=large_price,
            total_quantity=large_quantity * 2,
            listing_count=2,
        ),
    )


@pytest.mark.parametrize(
    ("levels", "requested", "availability", "fulfilled", "missing", "total"),
    [
        ([AuctionPriceLevel(100, 10, 1)], 4, "full", 4, 0, 400),
        ([AuctionPriceLevel(100, 5, 1), AuctionPriceLevel(120, 20, 1)], 15, "full", 15, 0, 1700),
        ([AuctionPriceLevel(100, 5, 1)], 8, "partial", 5, 3, 500),
        ([], 8, "unavailable", 0, 8, 0),
        ([AuctionPriceLevel(100, 5, 1), AuctionPriceLevel(120, 5, 1)], 10, "full", 10, 0, 1100),
    ],
)
def test_pricing_availability_and_totals(
    levels: list[AuctionPriceLevel],
    requested: int,
    availability: str,
    fulfilled: int,
    missing: int,
    total: int,
) -> None:
    quote = calculate_purchase_quote(
        item_id=123,
        requested_quantity=requested,
        price_levels=levels,
        fetched_at=FETCHED_AT,
        region="eu",
    )

    assert quote.availability == availability
    assert quote.fulfilled_quantity == fulfilled
    assert quote.missing_quantity == missing
    assert quote.total_cost_copper == total


def test_pricing_uses_correct_level_quantities_and_subtotals() -> None:
    snapshot = normalize_commodity_auctions(
        [auction(1, 2, 10), auction(1, 3, 10), auction(1, 20, 12)],
        fetched_at=FETCHED_AT,
        region="eu",
    )
    quote = calculate_purchase_quote(
        item_id=1,
        requested_quantity=15,
        price_levels=snapshot.price_levels_for(1),
        fetched_at=snapshot.fetched_at,
        region=snapshot.region,
    )

    assert [asdict(level) for level in quote.price_levels_used] == [
        {"unit_price_copper": 10, "quantity_taken": 5, "subtotal_copper": 50},
        {"unit_price_copper": 12, "quantity_taken": 10, "subtotal_copper": 120},
    ]
    assert quote.total_cost_copper == 170


def test_zero_price_and_very_large_integer_quotes_never_use_floats() -> None:
    large = 10**25
    quote = calculate_purchase_quote(
        item_id=1,
        requested_quantity=large + 2,
        price_levels=[AuctionPriceLevel(0, 2, 1), AuctionPriceLevel(large, large, 1)],
        fetched_at=FETCHED_AT,
        region="eu",
    )

    assert quote.total_cost_copper == large * large
    assert quote.price_levels_used[0].subtotal_copper == 0
    integer_values = [
        quote.item_id,
        quote.requested_quantity,
        quote.fulfilled_quantity,
        quote.missing_quantity,
        quote.total_cost_copper,
        *(
            value
            for level in quote.price_levels_used
            for value in (level.unit_price_copper, level.quantity_taken, level.subtotal_copper)
        ),
    ]
    assert all(type(value) is int for value in integer_values)
