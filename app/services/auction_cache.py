"""Lock-protected in-memory cache for normalized Auction House snapshots."""

import asyncio
import time
from collections.abc import Awaitable, Callable, Iterable
from datetime import UTC, datetime

from app.domain.auctions import AuctionSnapshot, normalize_commodity_auctions

AuctionLoader = Callable[[], Awaitable[Iterable[object]]]
MonotonicClock = Callable[[], float]
UtcClock = Callable[[], datetime]


def _utc_now() -> datetime:
    return datetime.now(UTC)


class AuctionSnapshotCache:
    """Reuse a snapshot until its TTL expires, coalescing concurrent refreshes."""

    def __init__(
        self,
        loader: AuctionLoader,
        *,
        region: str,
        ttl_seconds: int = 300,
        monotonic_clock: MonotonicClock = time.monotonic,
        utc_clock: UtcClock = _utc_now,
    ) -> None:
        if type(ttl_seconds) is not int or ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be a positive integer")
        self._loader = loader
        self._region = region
        self._ttl_seconds = ttl_seconds
        self._monotonic_clock = monotonic_clock
        self._utc_clock = utc_clock
        self._snapshot: AuctionSnapshot | None = None
        self._expires_at = 0.0
        self._refresh_lock = asyncio.Lock()

    @property
    def ttl_seconds(self) -> int:
        return self._ttl_seconds

    @property
    def current_snapshot(self) -> AuctionSnapshot | None:
        """Expose the installed immutable snapshot for diagnostics and tests."""

        return self._snapshot

    async def get_snapshot(self) -> AuctionSnapshot:
        """Return an unexpired snapshot, refreshing it exactly once when needed."""

        if self._snapshot is not None and self._monotonic_clock() < self._expires_at:
            return self._snapshot

        async with self._refresh_lock:
            if self._snapshot is not None and self._monotonic_clock() < self._expires_at:
                return self._snapshot

            records = await self._loader()
            candidate = normalize_commodity_auctions(
                records,
                fetched_at=self._utc_clock(),
                region=self._region,
            )
            self._snapshot = candidate
            self._expires_at = self._monotonic_clock() + self._ttl_seconds
            return candidate
