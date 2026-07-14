"""Tests for TTL reuse, refresh, failure safety, and concurrency."""

import asyncio
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta

import pytest

from app.exceptions import BlizzardUpstreamError
from app.services.auction_cache import AuctionSnapshotCache


class Clock:
    def __init__(self) -> None:
        self.monotonic_now = 0.0
        self.utc_now = datetime(2026, 7, 14, 20, 0, tzinfo=UTC)

    def monotonic(self) -> float:
        return self.monotonic_now

    def utc(self) -> datetime:
        return self.utc_now

    def advance(self, seconds: int) -> None:
        self.monotonic_now += seconds
        self.utc_now += timedelta(seconds=seconds)


def record(price: int = 100) -> dict[str, object]:
    return {"item": {"id": 1}, "quantity": 5, "unit_price": price}


@pytest.mark.asyncio
async def test_first_request_creates_snapshot_and_second_inside_ttl_reuses_it() -> None:
    calls = 0

    async def loader() -> Iterable[object]:
        nonlocal calls
        calls += 1
        return [record()]

    clock = Clock()
    cache = AuctionSnapshotCache(
        loader,
        region="eu",
        ttl_seconds=10,
        monotonic_clock=clock.monotonic,
        utc_clock=clock.utc,
    )

    first = await cache.get_snapshot()
    clock.advance(9)
    second = await cache.get_snapshot()

    assert first is second
    assert calls == 1
    assert first.fetched_at == datetime(2026, 7, 14, 20, 0, tzinfo=UTC)


@pytest.mark.asyncio
async def test_request_after_expiry_refreshes_snapshot() -> None:
    calls = 0

    async def loader() -> Iterable[object]:
        nonlocal calls
        calls += 1
        return [record(calls * 100)]

    clock = Clock()
    cache = AuctionSnapshotCache(
        loader,
        region="eu",
        ttl_seconds=10,
        monotonic_clock=clock.monotonic,
        utc_clock=clock.utc,
    )
    first = await cache.get_snapshot()
    clock.advance(10)
    second = await cache.get_snapshot()

    assert first is not second
    assert second.price_levels_for(1)[0].unit_price_copper == 200
    assert calls == 2


@pytest.mark.asyncio
async def test_concurrent_refresh_requests_make_one_upstream_fetch() -> None:
    calls = 0
    started = asyncio.Event()
    release = asyncio.Event()

    async def loader() -> Iterable[object]:
        nonlocal calls
        calls += 1
        started.set()
        await release.wait()
        return [record()]

    clock = Clock()
    cache = AuctionSnapshotCache(
        loader,
        region="eu",
        monotonic_clock=clock.monotonic,
        utc_clock=clock.utc,
    )
    first_task = asyncio.create_task(cache.get_snapshot())
    await started.wait()
    other_tasks = [asyncio.create_task(cache.get_snapshot()) for _ in range(4)]
    release.set()
    snapshots = await asyncio.gather(first_task, *other_tasks)

    assert calls == 1
    assert all(snapshot is snapshots[0] for snapshot in snapshots)


@pytest.mark.asyncio
async def test_failed_refresh_does_not_replace_installed_snapshot() -> None:
    calls = 0

    async def loader() -> Iterable[object]:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise BlizzardUpstreamError("sanitized failure")
        return [record(calls * 100)]

    clock = Clock()
    cache = AuctionSnapshotCache(
        loader,
        region="eu",
        ttl_seconds=10,
        monotonic_clock=clock.monotonic,
        utc_clock=clock.utc,
    )
    first = await cache.get_snapshot()
    clock.advance(10)

    with pytest.raises(BlizzardUpstreamError):
        await cache.get_snapshot()

    assert cache.current_snapshot is first
    refreshed = await cache.get_snapshot()
    assert refreshed is not first
    assert refreshed.price_levels_for(1)[0].unit_price_copper == 300
