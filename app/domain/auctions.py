"""Auction House normalization and quantity-aware pricing."""

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from types import MappingProxyType
from typing import Literal

from app.domain.currency import format_copper

PurchaseAvailability = Literal["full", "partial", "unavailable"]


def _is_integer(value: object) -> bool:
    return type(value) is int


@dataclass(frozen=True, slots=True)
class AuctionPriceLevel:
    """Combined supply available at one unit price."""

    unit_price_copper: int
    total_quantity: int
    listing_count: int

    def __post_init__(self) -> None:
        if not _is_integer(self.unit_price_copper) or self.unit_price_copper < 0:
            raise ValueError("unit_price_copper must be a non-negative integer")
        if not _is_integer(self.total_quantity) or self.total_quantity <= 0:
            raise ValueError("total_quantity must be a positive integer")
        if not _is_integer(self.listing_count) or self.listing_count <= 0:
            raise ValueError("listing_count must be a positive integer")


@dataclass(frozen=True, slots=True)
class AuctionSnapshot:
    """Read-only normalized view of one regional commodity auction response."""

    price_levels_by_item: Mapping[int, tuple[AuctionPriceLevel, ...]] = field(repr=False)
    raw_auction_count: int
    skipped_record_count: int
    fetched_at: datetime
    region: str

    def __post_init__(self) -> None:
        if self.fetched_at.tzinfo is None or self.fetched_at.utcoffset() is None:
            raise ValueError("fetched_at must be timezone-aware")

    @property
    def unique_item_count(self) -> int:
        return len(self.price_levels_by_item)

    def price_levels_for(self, item_id: int) -> tuple[AuctionPriceLevel, ...]:
        return self.price_levels_by_item.get(item_id, ())


@dataclass(frozen=True, slots=True)
class PriceLevelPurchase:
    """Quantity and subtotal taken from one normalized price level."""

    unit_price_copper: int
    quantity_taken: int
    subtotal_copper: int


@dataclass(frozen=True, slots=True)
class PurchaseQuote:
    """Deterministic purchase result for an item and requested quantity."""

    item_id: int
    requested_quantity: int
    fulfilled_quantity: int
    missing_quantity: int
    availability: PurchaseAvailability
    total_cost_copper: int
    formatted_total_cost: str
    fetched_at: datetime
    region: str
    price_levels_used: tuple[PriceLevelPurchase, ...]


def normalize_commodity_auctions(
    records: Iterable[object],
    *,
    fetched_at: datetime,
    region: str,
) -> AuctionSnapshot:
    """Group valid raw commodity records by item and ascending unit price."""

    if fetched_at.tzinfo is None or fetched_at.utcoffset() is None:
        raise ValueError("fetched_at must be timezone-aware")
    fetched_at = fetched_at.astimezone(UTC)

    grouped: dict[int, dict[int, list[int]]] = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    raw_auction_count = 0
    skipped_record_count = 0

    for record in records:
        raw_auction_count += 1
        if not isinstance(record, Mapping):
            skipped_record_count += 1
            continue

        item = record.get("item")
        item_id = item.get("id") if isinstance(item, Mapping) else None
        quantity = record.get("quantity")
        unit_price_copper = record.get("unit_price")
        if (
            not _is_integer(item_id)
            or item_id <= 0
            or not _is_integer(quantity)
            or quantity <= 0
            or not _is_integer(unit_price_copper)
            or unit_price_copper < 0
        ):
            skipped_record_count += 1
            continue

        aggregate = grouped[item_id][unit_price_copper]
        aggregate[0] += quantity
        aggregate[1] += 1

    normalized = {
        item_id: tuple(
            AuctionPriceLevel(
                unit_price_copper=unit_price_copper,
                total_quantity=totals[0],
                listing_count=totals[1],
            )
            for unit_price_copper, totals in sorted(price_groups.items())
        )
        for item_id, price_groups in grouped.items()
    }
    return AuctionSnapshot(
        price_levels_by_item=MappingProxyType(normalized),
        raw_auction_count=raw_auction_count,
        skipped_record_count=skipped_record_count,
        fetched_at=fetched_at,
        region=region,
    )


def calculate_purchase_quote(
    *,
    item_id: int,
    requested_quantity: int,
    price_levels: Iterable[AuctionPriceLevel],
    fetched_at: datetime,
    region: str,
) -> PurchaseQuote:
    """Consume ascending price levels until the request is filled or supply ends."""

    if not _is_integer(item_id) or item_id <= 0:
        raise ValueError("item_id must be a positive integer")
    if not _is_integer(requested_quantity) or requested_quantity <= 0:
        raise ValueError("requested_quantity must be a positive integer")

    remaining = requested_quantity
    total_cost_copper = 0
    used: list[PriceLevelPurchase] = []
    for level in price_levels:
        if remaining == 0:
            break
        quantity_taken = min(remaining, level.total_quantity)
        subtotal_copper = quantity_taken * level.unit_price_copper
        used.append(
            PriceLevelPurchase(
                unit_price_copper=level.unit_price_copper,
                quantity_taken=quantity_taken,
                subtotal_copper=subtotal_copper,
            )
        )
        total_cost_copper += subtotal_copper
        remaining -= quantity_taken

    fulfilled_quantity = requested_quantity - remaining
    if fulfilled_quantity == requested_quantity:
        availability: PurchaseAvailability = "full"
    elif fulfilled_quantity:
        availability = "partial"
    else:
        availability = "unavailable"

    return PurchaseQuote(
        item_id=item_id,
        requested_quantity=requested_quantity,
        fulfilled_quantity=fulfilled_quantity,
        missing_quantity=remaining,
        availability=availability,
        total_cost_copper=total_cost_copper,
        formatted_total_cost=format_copper(total_cost_copper),
        fetched_at=fetched_at,
        region=region,
        price_levels_used=tuple(used),
    )
