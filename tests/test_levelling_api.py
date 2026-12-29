"""Levelling checks use synthetic catalogue bounds, without recipe or market lookups."""

from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi.testclient import TestClient

from app.clients.blizzard import BlizzardClient
from app.domain.professions import ProfessionCatalogue
from app.exceptions import (
    BlizzardAuthenticationError,
    BlizzardInvalidResponseError,
    BlizzardTimeoutError,
    BlizzardUpstreamError,
    InvalidProfessionDataError,
    TargetSkillTierNotFoundError,
)
from app.main import create_app
from app.services.auction_cache import AuctionSnapshotCache
from app.services.profession_data import ProfessionDataService

BASE = "/api/professions/alchemy/midnight"
URL = f"{BASE}/levelling"


@pytest.fixture
def professions() -> Mock:
    service = Mock(spec=ProfessionDataService)
    service.ttl_seconds = 3600
    service.get_catalogue.return_value = ProfessionCatalogue(
        profession_id=1,
        profession_name="Alchemy",
        skill_tier_id=2,
        skill_tier_name="Midnight Alchemy",
        region="eu",
        categories=(),
        fetched_at=datetime(2026, 7, 16, 12, tzinfo=UTC),
        minimum_skill_level=5,
        maximum_skill_level=87,
    )
    return service


@pytest.fixture
def client(professions: Mock) -> Iterator[TestClient]:
    auctions = Mock(spec=AuctionSnapshotCache)
    app = create_app(
        blizzard_client=AsyncMock(spec=BlizzardClient),
        profession_service=professions,
        snapshot_cache=auctions,
    )
    with TestClient(app) as test_client:
        yield test_client
    professions.get_recipe.assert_not_awaited()
    auctions.get_snapshot.assert_not_awaited()


def test_levelling_reports_bounds_without_changing_summary(client: TestClient) -> None:
    metadata = {
        "profession_id": 1,
        "profession_name": "Alchemy",
        "skill_tier_id": 2,
        "skill_tier_name": "Midnight Alchemy",
        "region": "eu",
        "fetched_at": "2026-07-16T12:00:00Z",
    }
    response = client.get(URL)
    assert response.status_code == 200
    assert response.json() == {
        **metadata,
        "minimum_skill_level": 5,
        "maximum_skill_level": 87,
        "current_skill": None,
        "target_skill": None,
        "skill_points_needed": None,
        "estimated_crafts": None,
        "status": "skill_up_data_unverified",
    }
    assert client.get(BASE).json() == {
        **metadata,
        "category_count": 0,
        "recipe_count": 0,
        "cache_ttl_seconds": 3600,
    }


@pytest.mark.parametrize(
    ("current", "status", "points", "crafts"),
    [(5, "skill_up_data_unverified", 82, None), (87, "target_reached", 0, 0)],
)
def test_valid_range_distinguishes_points_from_crafts(
    client: TestClient, current: int, status: str, points: int, crafts: int | None
) -> None:
    response = client.get(URL, params={"current_skill": current, "target_skill": 87})
    assert response.status_code == 200
    body = response.json()
    assert body["current_skill"] == current
    assert body["target_skill"] == 87
    assert body["status"] == status
    assert body["skill_points_needed"] == points
    assert body["estimated_crafts"] == crafts


@pytest.mark.parametrize(("minimum", "maximum"), [(0, None), (None, 87), (None, None)])
def test_missing_bounds_prevent_estimates(
    client: TestClient, professions: Mock, minimum: int | None, maximum: int | None
) -> None:
    professions.get_catalogue.return_value = replace(
        professions.get_catalogue.return_value,
        minimum_skill_level=minimum,
        maximum_skill_level=maximum,
    )
    response = client.get(URL, params={"current_skill": 0, "target_skill": 10})
    assert response.status_code == 200
    body = response.json()
    assert body["minimum_skill_level"] == minimum
    assert body["maximum_skill_level"] == maximum
    assert body["current_skill"] == 0
    assert body["target_skill"] == 10
    assert body["status"] == "missing_skill_bounds"
    assert body["skill_points_needed"] is None
    assert body["estimated_crafts"] is None


@pytest.mark.parametrize(
    "query",
    [
        "current_skill=5",
        "target_skill=87",
        "current_skill=bad&target_skill=10",
        "current_skill=5&target_skill=6.5",
        "current_skill=-1&target_skill=5",
        "current_skill=9&target_skill=8",
        "current_skill=4&target_skill=20",
        "current_skill=5&target_skill=88",
    ],
)
def test_invalid_skill_range_returns_422(client: TestClient, query: str) -> None:
    assert client.get(f"{URL}?{query}").status_code == 422


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (TargetSkillTierNotFoundError, 404),
        (InvalidProfessionDataError, 502),
        (BlizzardAuthenticationError, 502),
        (BlizzardInvalidResponseError, 502),
        (BlizzardUpstreamError, 502),
        (BlizzardTimeoutError, 504),
    ],
)
def test_catalogue_errors_are_sanitized(
    client: TestClient, professions: Mock, error: type[Exception], status: int
) -> None:
    professions.get_catalogue.side_effect = error("private upstream details")
    response = client.get(URL)
    assert response.status_code == status
    assert set(response.json()) == {"detail"}
    assert "private upstream details" not in response.text


def test_openapi_documents_optional_skills_and_nullable_estimates(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    operation = schema["paths"][URL]["get"]
    params = {param["name"]: param for param in operation["parameters"]}
    assert set(params) == {"current_skill", "target_skill"}
    assert all(not param["required"] and param["in"] == "query" for param in params.values())
    response = operation["responses"]["200"]["content"]["application/json"]["schema"]
    model = schema["components"]["schemas"][response["$ref"].split("/")[-1]]
    for name in (
        "minimum_skill_level",
        "maximum_skill_level",
        "current_skill",
        "target_skill",
        "skill_points_needed",
        "estimated_crafts",
    ):
        assert {"type": "null"} in model["properties"][name]["anyOf"]
