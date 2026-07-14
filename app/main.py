"""FastAPI application factory and ASGI entry point."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.routes.auctions import router as auctions_router
from app.api.routes.health import router as health_router
from app.clients.blizzard import BlizzardClient
from app.core.config import get_settings


def create_app(blizzard_client: BlizzardClient | None = None) -> FastAPI:
    """Create the application, optionally injecting a mocked client for tests."""

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        if blizzard_client is not None:
            application.state.blizzard_client = blizzard_client
            yield
            return

        async with BlizzardClient(get_settings()) as runtime_client:
            application.state.blizzard_client = runtime_client
            yield

    application = FastAPI(
        title="WoW Profession Cost Planner",
        version="0.1.0",
        lifespan=lifespan,
    )
    application.include_router(health_router)
    application.include_router(auctions_router)
    return application


app = create_app()
