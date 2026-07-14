"""FastAPI route tests with an injected, fully mocked Blizzard client."""

from unittest.mock import AsyncMock

from fastapi.testclient import TestClient

from app.clients.blizzard import (
    BlizzardClient,
    CommodityAuction,
    CommodityAuctionsResponse,
    CommodityItem,
)
from app.exceptions import BlizzardAuthenticationError
from app.main import create_app


def test_health_does_not_contact_blizzard() -> None:
    client = AsyncMock(spec=BlizzardClient)
    app = create_app(blizzard_client=client)

    with TestClient(app) as test_client:
        response = test_client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    client.get_commodity_auctions.assert_not_awaited()


def test_auction_status_returns_summary_only() -> None:
    client = AsyncMock(spec=BlizzardClient)
    client.region = "eu"
    client.get_commodity_auctions.return_value = CommodityAuctionsResponse(
        auctions=[
            CommodityAuction(
                id=1,
                item=CommodityItem(id=190311),
                quantity=20,
                unit_price=12345,
                time_left="LONG",
            )
        ]
    )
    app = create_app(blizzard_client=client)

    with TestClient(app) as test_client:
        response = test_client.get("/api/auctions/status")

    assert response.status_code == 200
    assert response.json() == {
        "status": "available",
        "region": "eu",
        "auction_count": 1,
    }
    assert "auctions" not in response.json()


def test_auction_status_does_not_leak_secrets_or_upstream_errors() -> None:
    client = AsyncMock(spec=BlizzardClient)
    client.region = "eu"
    client.get_commodity_auctions.side_effect = BlizzardAuthenticationError(
        "fake-client-secret fake-token raw-upstream-error"
    )
    app = create_app(blizzard_client=client)

    with TestClient(app, raise_server_exceptions=False) as test_client:
        response = test_client.get("/api/auctions/status")

    assert response.status_code == 502
    response_text = response.text
    assert "fake-client-secret" not in response_text
    assert "fake-token" not in response_text
    assert "raw-upstream-error" not in response_text
