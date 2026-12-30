"""The public UI uses only packaged assets and leaves data access to the API."""

from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app.clients.blizzard import BlizzardClient
from app.main import create_app


def test_planner_is_same_origin_and_does_not_fetch_data_to_serve_html() -> None:
    upstream = AsyncMock(spec=BlizzardClient, region="eu")
    with TestClient(create_app(blizzard_client=upstream)) as client:
        response = client.get("/")
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/html")
        assert "default-src 'self'" in response.headers["content-security-policy"]
        assert "/assets/app.js" in response.text
        assert "/assets/styles.css" in response.text
        paths = client.get("/openapi.json").json()["paths"]
        assert "/" not in paths
        assert "/api/professions/alchemy/midnight/levelling/route" in paths
        assert client.get("/assets/%2e%2e/main.py").status_code == 404
        assert client.get("/main.py").status_code == 404
        assert client.get("/api/unknown").status_code == 404
    upstream.get_profession_index.assert_not_awaited()
    upstream.get_commodity_auctions.assert_not_awaited()


@pytest.mark.parametrize(
    ("name", "mime"),
    [
        ("app.js", "javascript"),
        ("addon.js", "javascript"),
        ("view.js", "javascript"),
        ("styles.css", "text/css"),
        ("mark.svg", "image/svg+xml"),
        ("midnight.webp", "image/webp"),
        ("items.webp", "image/webp"),
    ],
)
def test_assets(name: str, mime: str) -> None:
    with TestClient(create_app(blizzard_client=AsyncMock(region="eu"))) as client:
        response = client.get(f"/assets/{name}")
        assert response.status_code == 200
        assert mime in response.headers["content-type"]
        assert response.content
