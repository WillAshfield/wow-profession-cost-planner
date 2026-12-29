"""Cached orchestration for the target Blizzard profession catalogue and recipes."""

import asyncio
import time
from collections.abc import Callable
from datetime import UTC, datetime

from app.clients.blizzard import BlizzardClient
from app.domain.professions import (
    NamedReference,
    ProfessionCatalogue,
    RecipeDetail,
    discover_alchemy,
    discover_midnight_alchemy,
    normalize_catalogue,
    normalize_recipe,
)
from app.exceptions import RecipeNotInCatalogueError

MonotonicClock = Callable[[], float]
UtcClock = Callable[[], datetime]


def _utc_now() -> datetime:
    return datetime.now(UTC)


async def fetch_midnight_tier(
    client: BlizzardClient,
) -> tuple[NamedReference, NamedReference, dict[str, object]]:
    """Follow the same official references for the catalogue and the manual data audit."""

    profession = discover_alchemy(await client.get_profession_index())
    tier = discover_midnight_alchemy(await client.get_profession(profession.id))
    document = await client.get_profession_skill_tier(profession.id, tier.id)
    return profession, tier, document


class ProfessionDataService:
    """Cache static profession data; failed refreshes remain installed but are not served stale."""

    def __init__(
        self,
        client: BlizzardClient,
        *,
        ttl_seconds: int = 86_400,
        monotonic_clock: MonotonicClock = time.monotonic,
        utc_clock: UtcClock = _utc_now,
    ) -> None:
        if type(ttl_seconds) is not int or ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be a positive integer")
        self._client = client
        self._ttl_seconds = ttl_seconds
        self._monotonic_clock = monotonic_clock
        self._utc_clock = utc_clock
        self._catalogue: ProfessionCatalogue | None = None
        self._catalogue_expires_at = 0.0
        self._catalogue_lock = asyncio.Lock()
        self._recipes: dict[int, tuple[RecipeDetail, float]] = {}
        self._recipe_locks: dict[int, asyncio.Lock] = {}

    @property
    def ttl_seconds(self) -> int:
        return self._ttl_seconds

    @property
    def current_catalogue(self) -> ProfessionCatalogue | None:
        return self._catalogue

    async def get_catalogue(self) -> ProfessionCatalogue:
        now = self._monotonic_clock()
        if self._catalogue is not None and now < self._catalogue_expires_at:
            return self._catalogue
        async with self._catalogue_lock:
            now = self._monotonic_clock()
            if self._catalogue is not None and now < self._catalogue_expires_at:
                return self._catalogue
            profession, skill_tier, document = await fetch_midnight_tier(self._client)
            candidate = normalize_catalogue(
                document,
                profession=profession,
                skill_tier=skill_tier,
                region=self._client.region,
                fetched_at=self._utc_clock(),
            )
            self._catalogue = candidate
            self._catalogue_expires_at = self._monotonic_clock() + self._ttl_seconds
            return candidate

    async def get_recipe(self, recipe_id: int) -> RecipeDetail:
        catalogue = await self.get_catalogue()
        if recipe_id not in catalogue.recipe_ids:
            raise RecipeNotInCatalogueError(
                "The requested recipe is not in the Midnight Alchemy catalogue."
            )
        cached = self._recipes.get(recipe_id)
        now = self._monotonic_clock()
        if cached is not None and now < cached[1]:
            return cached[0]
        lock = self._recipe_locks.setdefault(recipe_id, asyncio.Lock())
        async with lock:
            cached = self._recipes.get(recipe_id)
            now = self._monotonic_clock()
            if cached is not None and now < cached[1]:
                return cached[0]
            candidate = normalize_recipe(
                await self._client.get_recipe(recipe_id),
                expected_recipe_id=recipe_id,
                region=self._client.region,
                fetched_at=self._utc_clock(),
            )
            self._recipes[recipe_id] = (
                candidate,
                self._monotonic_clock() + self._ttl_seconds,
            )
            return candidate
