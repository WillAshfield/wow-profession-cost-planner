"""Sanitized Auction House snapshot and quantity-aware quote routes."""

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field

from app.domain.auctions import AuctionSnapshot, PurchaseAvailability, calculate_purchase_quote
from app.exceptions import (
    BlizzardAuthenticationError,
    BlizzardInvalidResponseError,
    BlizzardTimeoutError,
    BlizzardUpstreamError,
)
from app.services.auction_cache import AuctionSnapshotCache

router = APIRouter(prefix="/api/auctions", tags=["auctions"])


class AuctionStatusResponse(BaseModel):
    status: Literal["available"]
    region: str
    auction_count: int = Field(ge=0, description="Raw record count retained for compatibility.")
    raw_auction_count: int = Field(ge=0)
    unique_item_count: int = Field(ge=0)
    skipped_record_count: int = Field(ge=0)
    fetched_at: datetime
    cache_ttl_seconds: int = Field(gt=0)


class PriceLevelUsedResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    unit_price_copper: int = Field(ge=0)
    quantity_taken: int = Field(gt=0)
    subtotal_copper: int = Field(ge=0)


class PurchaseQuoteResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    item_id: int = Field(gt=0)
    requested_quantity: int = Field(gt=0)
    fulfilled_quantity: int = Field(ge=0)
    missing_quantity: int = Field(ge=0)
    availability: PurchaseAvailability
    total_cost_copper: int = Field(ge=0)
    formatted_total_cost: str
    region: str
    fetched_at: datetime
    price_levels_used: list[PriceLevelUsedResponse]


def get_snapshot_cache(request: Request) -> AuctionSnapshotCache:
    return request.app.state.auction_snapshot_cache


async def _get_snapshot(cache: AuctionSnapshotCache) -> AuctionSnapshot:
    try:
        return await cache.get_snapshot()
    except BlizzardTimeoutError:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Blizzard auction data timed out.",
        ) from None
    except BlizzardAuthenticationError:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Blizzard authentication is unavailable.",
        ) from None
    except (BlizzardInvalidResponseError, BlizzardUpstreamError):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Blizzard auction data is unavailable.",
        ) from None


@router.get("/status", response_model=AuctionStatusResponse)
async def auction_status(
    cache: Annotated[AuctionSnapshotCache, Depends(get_snapshot_cache)],
) -> AuctionStatusResponse:
    """Return only an availability summary, never the full auction dataset."""

    snapshot = await _get_snapshot(cache)

    return AuctionStatusResponse(
        status="available",
        region=snapshot.region,
        auction_count=snapshot.raw_auction_count,
        raw_auction_count=snapshot.raw_auction_count,
        unique_item_count=snapshot.unique_item_count,
        skipped_record_count=snapshot.skipped_record_count,
        fetched_at=snapshot.fetched_at,
        cache_ttl_seconds=cache.ttl_seconds,
    )


@router.get(
    "/items/{item_id}/quote",
    response_model=PurchaseQuoteResponse,
    summary="Quote a quantity of one commodity item",
    description=(
        "Uses the cached regional Auction House snapshot and consumes the cheapest available "
        "price levels first. Item names are not available in this milestone."
    ),
)
async def auction_item_quote(
    item_id: Annotated[int, Path(gt=0, description="Blizzard item ID")],
    quantity: Annotated[int, Query(gt=0, description="Number of units to purchase")],
    cache: Annotated[AuctionSnapshotCache, Depends(get_snapshot_cache)],
) -> PurchaseQuoteResponse:
    """Return a full, partial, or unavailable quantity-aware purchase quote."""

    snapshot = await _get_snapshot(cache)
    quote = calculate_purchase_quote(
        item_id=item_id,
        requested_quantity=quantity,
        price_levels=snapshot.price_levels_for(item_id),
        fetched_at=snapshot.fetched_at,
        region=snapshot.region,
    )
    return PurchaseQuoteResponse.model_validate(quote)
