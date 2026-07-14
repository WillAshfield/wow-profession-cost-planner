"""FastAPI route tests with an injected, fully mocked Blizzard client."""

from datetime import datetime
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app.clients.blizzard import BlizzardClient, CommodityAuctionsResponse
from app.exceptions import BlizzardAuthenticationError, BlizzardTimeoutError
from app.main import create_app


def auction(item_id: int, quantity: int, unit_price: int) -> dict[str, object]:
    return {"item": {"id": item_id}, "quantity": quantity, "unit_price": unit_price}


def mocked_client(records: list[object]) -> AsyncMock:
    client = AsyncMock(spec=BlizzardClient)
    client.region = "eu"
    client.get_commodity_auctions.return_value = CommodityAuctionsResponse(auctions=records)
    return client


def test_health_does_not_contact_blizzard() -> None:
    client = mocked_client([])
    app = create_app(blizzard_client=client)

    with TestClient(app) as test_client:
        response = test_client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    client.get_commodity_auctions.assert_not_awaited()


def test_auction_status_returns_cached_snapshot_summary_only() -> None:
    client = mocked_client([auction(190311, 20, 12345), {"quantity": 1}])
    app = create_app(blizzard_client=client, auction_cache_ttl_seconds=300)

    with TestClient(app) as test_client:
        first = test_client.get("/api/auctions/status")
        second = test_client.get("/api/auctions/status")

    assert first.status_code == 200
    body = first.json()
    assert body["status"] == "available"
    assert body["region"] == "eu"
    assert body["auction_count"] == 2
    assert body["raw_auction_count"] == 2
    assert body["unique_item_count"] == 1
    assert body["skipped_record_count"] == 1
    assert body["cache_ttl_seconds"] == 300
    assert datetime.fromisoformat(body["fetched_at"].replace("Z", "+00:00")).tzinfo is not None
    assert "auctions" not in body
    assert second.json() == body
    assert client.get_commodity_auctions.await_count == 1


def test_successful_full_quote_consumes_cheapest_levels_first() -> None:
    client = mocked_client([auction(12345, 5, 100_000), auction(12345, 20, 120_000)])
    app = create_app(blizzard_client=client)

    with TestClient(app) as test_client:
        response = test_client.get("/api/auctions/items/12345/quote?quantity=15")

    assert response.status_code == 200
    body = response.json()
    assert body["item_id"] == 12345
    assert body["requested_quantity"] == 15
    assert body["fulfilled_quantity"] == 15
    assert body["missing_quantity"] == 0
    assert body["availability"] == "full"
    assert body["total_cost_copper"] == 1_700_000
    assert body["formatted_total_cost"] == "170g 0s 0c"
    assert body["price_levels_used"] == [
        {
            "unit_price_copper": 100_000,
            "quantity_taken": 5,
            "subtotal_copper": 500_000,
        },
        {
            "unit_price_copper": 120_000,
            "quantity_taken": 10,
            "subtotal_copper": 1_200_000,
        },
    ]
    assert "auctions" not in body


@pytest.mark.parametrize(
    ("item_id", "records", "expected"),
    [
        (
            1,
            [auction(1, 3, 100)],
            {
                "availability": "partial",
                "fulfilled_quantity": 3,
                "missing_quantity": 2,
                "total_cost_copper": 300,
            },
        ),
        (
            2,
            [auction(1, 3, 100)],
            {
                "availability": "unavailable",
                "fulfilled_quantity": 0,
                "missing_quantity": 5,
                "total_cost_copper": 0,
            },
        ),
    ],
)
def test_partial_and_unavailable_quotes(
    item_id: int, records: list[object], expected: dict[str, object]
) -> None:
    app = create_app(blizzard_client=mocked_client(records))

    with TestClient(app) as test_client:
        response = test_client.get(f"/api/auctions/items/{item_id}/quote?quantity=5")

    assert response.status_code == 200
    for key, value in expected.items():
        assert response.json()[key] == value


@pytest.mark.parametrize(
    "path",
    [
        "/api/auctions/items/0/quote?quantity=1",
        "/api/auctions/items/-1/quote?quantity=1",
        "/api/auctions/items/not-an-int/quote?quantity=1",
        "/api/auctions/items/1/quote?quantity=0",
        "/api/auctions/items/1/quote?quantity=-1",
        "/api/auctions/items/1/quote?quantity=not-an-int",
        "/api/auctions/items/1/quote",
    ],
)
def test_invalid_item_id_and_quantity_return_validation_response(path: str) -> None:
    client = mocked_client([])
    app = create_app(blizzard_client=client)

    with TestClient(app) as test_client:
        response = test_client.get(path)

    assert response.status_code == 422
    client.get_commodity_auctions.assert_not_awaited()


def test_quote_endpoint_reuses_cached_snapshot() -> None:
    client = mocked_client([auction(1, 10, 100)])
    app = create_app(blizzard_client=client)

    with TestClient(app) as test_client:
        first = test_client.get("/api/auctions/items/1/quote?quantity=1")
        second = test_client.get("/api/auctions/items/1/quote?quantity=2")

    assert first.status_code == second.status_code == 200
    assert client.get_commodity_auctions.await_count == 1


@pytest.mark.parametrize(
    ("error", "expected_status"),
    [
        (BlizzardAuthenticationError("fake-client-secret fake-token raw-upstream-error"), 502),
        (BlizzardTimeoutError("fake-client-secret fake-token raw-upstream-error"), 504),
    ],
)
def test_upstream_errors_are_sanitized(error: Exception, expected_status: int) -> None:
    client = mocked_client([])
    client.get_commodity_auctions.side_effect = error
    app = create_app(blizzard_client=client)

    with TestClient(app, raise_server_exceptions=False) as test_client:
        response = test_client.get("/api/auctions/items/1/quote?quantity=1")

    assert response.status_code == expected_status
    response_text = response.text
    assert "fake-client-secret" not in response_text
    assert "fake-token" not in response_text
    assert "raw-upstream-error" not in response_text
    assert "auctions" not in response_text
