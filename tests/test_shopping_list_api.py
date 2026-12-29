"""Midnight Alchemy shopping list HTTP contract using synthetic data."""

from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi.testclient import TestClient

from app.clients.blizzard import BlizzardClient
from app.domain.auctions import normalize_commodity_auctions
from app.domain.professions import CraftedQuantity, RecipeDetail, RecipeReagent
from app.exceptions import (
    BlizzardAuthenticationError,
    BlizzardInvalidResponseError,
    BlizzardTimeoutError,
    BlizzardUpstreamError,
    InvalidProfessionDataError,
)
from app.main import create_app
from app.services.auction_cache import AuctionSnapshotCache
from app.services.profession_data import ProfessionDataService

URL = "/api/professions/alchemy/midnight/shopping-list"
SNAPSHOT_TIME = datetime(2026, 7, 16, 12, 15, tzinfo=UTC)


@pytest.fixture
def professions() -> Mock:
    potion = RecipeDetail(
        recipe_id=10,
        recipe_name="Example Potion",
        description=None,
        reagents=(RecipeReagent(item_id=100, item_name="Shared Herb", quantity=2),),
        crafted_quantity=CraftedQuantity(value=4),
        region="eu",
        fetched_at=datetime(2026, 7, 16, 12, tzinfo=UTC),
    )
    recipes = {
        10: potion,
        11: replace(
            potion,
            recipe_id=11,
            recipe_name="Example Flask",
            reagents=(RecipeReagent(item_id=100, item_name="Shared Herb", quantity=1),),
            crafted_quantity=None,
            fetched_at=datetime(2026, 7, 16, 12, 5, tzinfo=UTC),
        ),
        12: replace(potion, recipe_id=12, recipe_name="Unreported", reagents=()),
    }
    service = Mock(spec=ProfessionDataService)
    service.get_catalogue.return_value.recipe_ids = frozenset(recipes)
    service.get_recipe.side_effect = recipes.__getitem__
    return service


@pytest.fixture
def auctions() -> Mock:
    cache = Mock(spec=AuctionSnapshotCache)
    cache.get_snapshot.return_value = normalize_commodity_auctions(
        [
            {"item": {"id": 100}, "quantity": 3, "unit_price": 100},
            {"item": {"id": 100}, "quantity": 4, "unit_price": 125},
        ],
        fetched_at=SNAPSHOT_TIME,
        region="eu",
    )
    return cache


@pytest.fixture
def client(professions: Mock, auctions: Mock) -> Iterator[TestClient]:
    app = create_app(
        blizzard_client=AsyncMock(spec=BlizzardClient),
        profession_service=professions,
        snapshot_cache=auctions,
    )
    with TestClient(app) as test_client:
        yield test_client


def test_combines_duplicate_crafts_and_prices_shared_supply_once(
    client: TestClient, professions: Mock, auctions: Mock
) -> None:
    rows = [{"recipe_id": 11}, {"recipe_id": 10, "crafts": 2}, {"recipe_id": 10}]
    response = client.post(URL, json={"recipes": rows})
    assert response.status_code == 200
    assert professions.get_recipe.await_count == 2
    auctions.get_snapshot.assert_awaited_once_with()
    assert response.json() == {
        "region": "eu",
        "recipes": [
            {
                "recipe_id": 10,
                "recipe_name": "Example Potion",
                "crafts": 3,
                "crafted_quantity": {"value": 4, "minimum": None, "maximum": None},
                "has_reagents": True,
                "recipe_fetched_at": "2026-07-16T12:00:00Z",
            },
            {
                "recipe_id": 11,
                "recipe_name": "Example Flask",
                "crafts": 1,
                "crafted_quantity": None,
                "has_reagents": True,
                "recipe_fetched_at": "2026-07-16T12:05:00Z",
            },
        ],
        "reagents": [
            {
                "item_id": 100,
                "item_name": "Shared Herb",
                "contributions": [
                    {"recipe_id": 10, "quantity_per_craft": 2, "required_quantity": 6},
                    {"recipe_id": 11, "quantity_per_craft": 1, "required_quantity": 1},
                ],
                "required_quantity": 7,
                "fulfilled_quantity": 7,
                "missing_quantity": 0,
                "availability": "full",
                "known_subtotal_copper": 800,
                "formatted_known_subtotal": "8s 0c",
                "price_levels_used": [
                    {"unit_price_copper": 100, "quantity_taken": 3, "subtotal_copper": 300},
                    {"unit_price_copper": 125, "quantity_taken": 4, "subtotal_copper": 500},
                ],
            }
        ],
        "availability": "full",
        "known_subtotal_copper": 800,
        "formatted_known_subtotal": "8s 0c",
        "total_cost_copper": 800,
        "formatted_total_cost": "8s 0c",
        "auction_snapshot_fetched_at": "2026-07-16T12:15:00Z",
    }


@pytest.mark.parametrize(
    ("recipes", "availability", "subtotal", "missing"),
    [
        ([{"recipe_id": 10, "crafts": 4}, {"recipe_id": 11}], "partial", 800, 2),
        ([{"recipe_id": 10}, {"recipe_id": 12}], "partial", 200, 0),
        ([{"recipe_id": 10}, {"recipe_id": 12}], "unavailable", 0, 2),
        ([{"recipe_id": 12}], "no_reagents", 0, None),
    ],
)
def test_incomplete_lists_never_expose_a_complete_total(
    client: TestClient,
    auctions: Mock,
    recipes: list[dict[str, int]],
    availability: str,
    subtotal: int,
    missing: int | None,
) -> None:
    if availability == "unavailable":
        auctions.get_snapshot.return_value = normalize_commodity_auctions(
            [], fetched_at=SNAPSHOT_TIME, region="eu"
        )
    response = client.post(URL, json={"recipes": recipes})
    assert response.status_code == 200
    body = response.json()
    assert body["availability"] == availability
    assert body["known_subtotal_copper"] == subtotal
    assert body["total_cost_copper"] is None
    assert body["formatted_total_cost"] is None
    for recipe in body["recipes"]:
        assert recipe["has_reagents"] == (recipe["recipe_id"] != 12)
    if missing is None:
        assert body["reagents"] == []
        assert body["auction_snapshot_fetched_at"] is None
        auctions.get_snapshot.assert_not_awaited()
    else:
        assert body["reagents"][0]["missing_quantity"] == missing
        assert body["auction_snapshot_fetched_at"] == "2026-07-16T12:15:00Z"


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"recipes": []},
        {"recipes": [{}]},
        {"recipes": [{"recipe_id": 10}], "extra": 1},
        {"recipes": [{"recipe_id": 10, "extra": 1}]},
        *[
            {"recipes": [{"recipe_id": 10}, {"recipe_id": 11, field: value}]}
            for field in ("recipe_id", "crafts")
            for value in (0, -1, True, 1.0, "1", None)
        ],
    ],
)
def test_invalid_request_skips_all_lookups(
    client: TestClient, professions: Mock, auctions: Mock, payload: dict[str, object]
) -> None:
    assert client.post(URL, json=payload).status_code == 422
    professions.get_catalogue.assert_not_awaited()
    professions.get_recipe.assert_not_awaited()
    auctions.get_snapshot.assert_not_awaited()


def test_unknown_member_rejects_list_before_detail_lookups(
    client: TestClient, professions: Mock, auctions: Mock
) -> None:
    response = client.post(URL, json={"recipes": [{"recipe_id": 10}, {"recipe_id": 99}]})
    assert response.status_code == 404
    professions.get_recipe.assert_not_awaited()
    auctions.get_snapshot.assert_not_awaited()


@pytest.mark.parametrize(
    ("source", "error", "status"),
    [
        ("catalogue", BlizzardAuthenticationError, 502),
        ("recipe", InvalidProfessionDataError, 502),
        ("recipe", BlizzardTimeoutError, 504),
        ("auction", BlizzardInvalidResponseError, 502),
        ("auction", BlizzardUpstreamError, 502),
        ("auction", BlizzardTimeoutError, 504),
    ],
)
def test_upstream_failures_are_sanitized(
    client: TestClient,
    professions: Mock,
    auctions: Mock,
    source: str,
    error: type[Exception],
    status: int,
) -> None:
    methods = {
        "catalogue": professions.get_catalogue,
        "recipe": professions.get_recipe,
        "auction": auctions.get_snapshot,
    }
    methods[source].side_effect = error("private upstream details")
    response = client.post(URL, json={"recipes": [{"recipe_id": 10}]})
    assert response.status_code == status
    assert set(response.json()) == {"detail"}
    assert "private upstream details" not in response.text
    if source != "auction":
        auctions.get_snapshot.assert_not_awaited()


def test_openapi_documents_shopping_list_input_and_nullable_output(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    operation = schema["paths"][URL]["post"]
    models = schema["components"]["schemas"]
    request = operation["requestBody"]["content"]["application/json"]["schema"]
    payload = models[request["$ref"].split("/")[-1]]
    recipes = payload["properties"]["recipes"]
    entry = models[recipes["items"]["$ref"].split("/")[-1]]
    assert recipes["minItems"] == 1
    assert payload["additionalProperties"] is entry["additionalProperties"] is False
    assert entry["properties"]["crafts"]["default"] == 1
    for name in ("recipe_id", "crafts"):
        assert entry["properties"][name]["type"] == "integer"
        assert entry["properties"][name]["exclusiveMinimum"] == 0

    response = operation["responses"]["200"]["content"]["application/json"]["schema"]
    model = models[response["$ref"].split("/")[-1]]
    for name in ("total_cost_copper", "formatted_total_cost", "auction_snapshot_fetched_at"):
        assert name in model["required"]
        assert {"type": "null"} in model["properties"][name]["anyOf"]
