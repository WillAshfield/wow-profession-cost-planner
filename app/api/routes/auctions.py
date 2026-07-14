"""Sanitized Auction House availability route."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from app.clients.blizzard import BlizzardClient
from app.exceptions import (
    BlizzardAuthenticationError,
    BlizzardInvalidResponseError,
    BlizzardTimeoutError,
    BlizzardUpstreamError,
)

router = APIRouter(prefix="/api/auctions", tags=["auctions"])


class AuctionStatusResponse(BaseModel):
    status: Literal["available"]
    region: str
    auction_count: int = Field(ge=0)


def get_blizzard_client(request: Request) -> BlizzardClient:
    return request.app.state.blizzard_client


@router.get("/status", response_model=AuctionStatusResponse)
async def auction_status(
    client: Annotated[BlizzardClient, Depends(get_blizzard_client)],
) -> AuctionStatusResponse:
    """Return only an availability summary, never the full auction dataset."""

    try:
        auctions = await client.get_commodity_auctions()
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

    return AuctionStatusResponse(
        status="available",
        region=client.region,
        auction_count=len(auctions.auctions),
    )
