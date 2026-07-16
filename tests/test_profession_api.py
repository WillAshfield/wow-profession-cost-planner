"""FastAPI tests for safe Midnight Alchemy endpoints and injected services."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi.testclient import TestClient

from app.clients.blizzard import BlizzardClient
from app.domain.professions import (
    CategoryMembership,
    CraftedQuantity,
    ProfessionCatalogue,
    ProfessionCategory,
    RecipeDetail,
    RecipeReagent,
    RecipeSummary,
)
from app.exceptions import (
    BlizzardAuthenticationError,
    BlizzardInvalidResponseError,
    BlizzardTimeoutError,
    RecipeNotInCatalogueError,
    TargetProfessionNotFoundError,
    TargetSkillTierNotFoundError,
)
from app.main import create_app
from app.services.profession_data import ProfessionDataService

NOW = datetime(2026, 7, 16, 12, 0, tzinfo=UTC)


def catalogue() -> ProfessionCatalogue:
    membership = CategoryMembership(category_id=None, category_name="Potions")
    summary = RecipeSummary(
        recipe_id=10,
        recipe_name="Midnight Potion",
        category_memberships=(membership,),
    )
    return ProfessionCatalogue(
        profession_id=171,
        profession_name="Alchemy",
        skill_tier_id=3000,
        skill_tier_name="Midnight Alchemy",
        region="eu",
        categories=(
            ProfessionCategory(
                category_id=None,
                category_name="Potions",
                recipes=(summary,),
            ),
        ),
        fetched_at=NOW,
    )


def recipe(reagents: tuple[RecipeReagent, ...] = ()) -> RecipeDetail:
    return RecipeDetail(
        recipe_id=10,
        recipe_name="Midnight Potion",
        description=None,
        reagents=reagents,
        crafted_quantity=CraftedQuantity(value=1),
        region="eu",
        fetched_at=NOW,
    )


def mocked_service() -> Mock:
    target = Mock(spec=ProfessionDataService)
    target.ttl_seconds = 86_400
    target.get_catalogue = AsyncMock(return_value=catalogue())
    target.get_recipe = AsyncMock(
        return_value=recipe((RecipeReagent(item_id=100, item_name="Silvermoon Herb", quantity=2),))
    )
    return target


def dummy_client() -> AsyncMock:
    client = AsyncMock(spec=BlizzardClient)
    client.region = "eu"
    return client


def test_successful_summary_and_catalogue_do_not_fetch_recipe_details() -> None:
    profession_service = mocked_service()
    app = create_app(blizzard_client=dummy_client(), profession_service=profession_service)
    with TestClient(app) as client:
        summary = client.get("/api/professions/alchemy/midnight")
        recipes = client.get("/api/professions/alchemy/midnight/recipes")
    assert summary.status_code == 200
    assert summary.json() == {
        "profession_id": 171,
        "profession_name": "Alchemy",
        "skill_tier_id": 3000,
        "skill_tier_name": "Midnight Alchemy",
        "region": "eu",
        "category_count": 1,
        "recipe_count": 1,
        "fetched_at": "2026-07-16T12:00:00Z",
        "cache_ttl_seconds": 86_400,
    }
    body = recipes.json()
    assert body["recipe_count"] == 1
    assert body["categories"][0]["recipes"][0]["category_memberships"] == [
        {"category_id": None, "category_name": "Potions"}
    ]
    profession_service.get_recipe.assert_not_awaited()


def test_successful_recipe_detail_and_recipe_with_no_reagents() -> None:
    profession_service = mocked_service()
    app = create_app(blizzard_client=dummy_client(), profession_service=profession_service)
    with TestClient(app) as client:
        response = client.get("/api/professions/alchemy/midnight/recipes/10")
        profession_service.get_recipe.return_value = recipe()
        empty = client.get("/api/professions/alchemy/midnight/recipes/10")
    assert response.status_code == 200
    assert response.json()["reagents"] == [
        {"item_id": 100, "item_name": "Silvermoon Herb", "quantity": 2}
    ]
    assert response.json()["crafted_quantity"] == {
        "value": 1,
        "minimum": None,
        "maximum": None,
    }
    assert empty.status_code == 200
    assert empty.json()["reagents"] == []


@pytest.mark.parametrize("recipe_id", ["0", "-1", "not-an-int"])
def test_invalid_recipe_id_returns_validation_response(recipe_id: str) -> None:
    profession_service = mocked_service()
    app = create_app(blizzard_client=dummy_client(), profession_service=profession_service)
    with TestClient(app) as client:
        response = client.get(f"/api/professions/alchemy/midnight/recipes/{recipe_id}")
    assert response.status_code == 422
    profession_service.get_recipe.assert_not_awaited()


@pytest.mark.parametrize(
    ("error", "status_code"),
    [
        (RecipeNotInCatalogueError("raw secret fake-token"), 404),
        (TargetProfessionNotFoundError("raw secret fake-token"), 404),
        (TargetSkillTierNotFoundError("raw secret fake-token"), 404),
        (BlizzardAuthenticationError("raw secret fake-token"), 502),
        (BlizzardInvalidResponseError("raw secret fake-token"), 502),
        (BlizzardTimeoutError("raw secret fake-token"), 504),
    ],
)
def test_profession_errors_are_safely_translated(error: Exception, status_code: int) -> None:
    profession_service = mocked_service()
    profession_service.get_catalogue.side_effect = error
    profession_service.get_recipe.side_effect = error
    app = create_app(blizzard_client=dummy_client(), profession_service=profession_service)
    with TestClient(app, raise_server_exceptions=False) as client:
        summary = client.get("/api/professions/alchemy/midnight")
        detail = client.get("/api/professions/alchemy/midnight/recipes/10")
    assert summary.status_code == status_code
    assert detail.status_code == status_code
    combined = summary.text + detail.text
    assert "raw secret" not in combined
    assert "fake-token" not in combined


def test_openapi_documents_explicit_profession_response_models() -> None:
    app = create_app(blizzard_client=dummy_client(), profession_service=mocked_service())
    schema = app.openapi()
    for path in (
        "/api/professions/alchemy/midnight",
        "/api/professions/alchemy/midnight/recipes",
        "/api/professions/alchemy/midnight/recipes/{recipe_id}",
    ):
        response = schema["paths"][path]["get"]["responses"]["200"]
        assert "$ref" in response["content"]["application/json"]["schema"]
