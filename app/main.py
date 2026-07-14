"""FastAPI application factory and ASGI entry point."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.routes.auctions import router as auctions_router
from app.api.routes.health import router as health_router
from app.clients.blizzard import BlizzardClient
from app.core.config import get_settings
from app.services.auction_cache import AuctionSnapshotCache


def _create_snapshot_cache(
    client: BlizzardClient,
    *,
    ttl_seconds: int,
) -> AuctionSnapshotCache:
    async def load_records() -> list[object]:
        response = await client.get_commodity_auctions()
        return response.auctions

    return AuctionSnapshotCache(
        load_records,
        region=client.region,
        ttl_seconds=ttl_seconds,
    )


def create_app(
    blizzard_client: BlizzardClient | None = None,
    *,
    snapshot_cache: AuctionSnapshotCache | None = None,
    auction_cache_ttl_seconds: int = 300,
) -> FastAPI:
    """Create the application, optionally injecting a mocked client for tests."""

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        if blizzard_client is not None:
            application.state.blizzard_client = blizzard_client
            application.state.auction_snapshot_cache = snapshot_cache or _create_snapshot_cache(
                blizzard_client,
                ttl_seconds=auction_cache_ttl_seconds,
            )
            yield
            return

        settings = get_settings()
        async with BlizzardClient(settings) as runtime_client:
            application.state.blizzard_client = runtime_client
            application.state.auction_snapshot_cache = _create_snapshot_cache(
                runtime_client,
                ttl_seconds=settings.auction_cache_ttl_seconds,
            )
            yield

    application = FastAPI(
        title="WoW Profession Cost Planner",
        version="0.2.0",
        lifespan=lifespan,
    )
    application.include_router(health_router)
    application.include_router(auctions_router)
    return application


app = create_app()
