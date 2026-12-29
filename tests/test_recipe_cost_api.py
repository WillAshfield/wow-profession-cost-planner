"""Recipe cost HTTP contract with synthetic recipe and auction data."""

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
    RecipeNotInCatalogueError,
)
from app.main import create_app
from app.services.auction_cache import AuctionSnapshotCache
from app.services.profession_data import ProfessionDataService

COST_PATH = "/api/professions/alchemy/midnight/recipes/{recipe_id}/cost"
URL = COST_PATH.format(recipe_id=10)
SNAPSHOT_TIME = datetime(2026, 7, 16, 12, 15, tzinfo=UTC)
BLIZZARD_ERRORS = [
    (BlizzardAuthenticationError, 502),
    (BlizzardTimeoutError, 504),
    (BlizzardUpstreamError, 502),
    (BlizzardInvalidResponseError, 502),
]


@pytest.fixture
def professions() -> Mock:
    service = Mock(spec=ProfessionDataService)
    service.get_recipe.return_value = RecipeDetail(
        recipe_id=10,
        recipe_name="Example Potion",
        description=None,
        reagents=(RecipeReagent(item_id=100, item_name="Example Herb", quantity=2),),
        crafted_quantity=CraftedQuantity(minimum=2, maximum=4),
        region="eu",
        fetched_at=datetime(2026, 7, 16, 12, tzinfo=UTC),
    )
    return service


@pytest.fixture
def auctions() -> Mock:
    cache = Mock(spec=AuctionSnapshotCache)
    cache.get_snapshot.return_value = normalize_commodity_auctions(
        [
            {"item": {"id": 100}, "quantity": 4, "unit_price": 125},
            {"item": {"id": 100}, "quantity": 2, "unit_price": 100},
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


def test_cost_defaults_to_one_craft(client: TestClient, professions: Mock, auctions: Mock) -> None:
    response = client.get(URL)
    assert response.status_code == 200
    professions.get_recipe.assert_awaited_once_with(10)
    auctions.get_snapshot.assert_awaited_once_with()
    assert response.json() == {
        "recipe_id": 10,
        "recipe_name": "Example Potion",
        "region": "eu",
        "crafts": 1,
        "crafted_quantity": {"value": None, "minimum": 2, "maximum": 4},
        "availability": "full",
        "reagents": [
            {
                "item_id": 100,
                "item_name": "Example Herb",
                "quantity_per_craft": 2,
                "required_quantity": 2,
                "fulfilled_quantity": 2,
                "missing_quantity": 0,
                "availability": "full",
                "known_subtotal_copper": 200,
                "formatted_known_subtotal": "2s 0c",
                "price_levels_used": [
                    {"unit_price_copper": 100, "quantity_taken": 2, "subtotal_copper": 200}
                ],
            }
        ],
        "known_subtotal_copper": 200,
        "formatted_known_subtotal": "2s 0c",
        "total_cost_copper": 200,
        "formatted_total_cost": "2s 0c",
        "auction_snapshot_fetched_at": "2026-07-16T12:15:00Z",
        "recipe_fetched_at": "2026-07-16T12:00:00Z",
    }


def test_multiple_crafts_use_both_price_levels(client: TestClient) -> None:
    response = client.get(URL, params={"crafts": 3})
    assert response.status_code == 200
    body = response.json()
    assert body["crafts"] == 3
    assert body["availability"] == "full"
    assert body["total_cost_copper"] == body["known_subtotal_copper"] == 700
    assert body["reagents"][0]["required_quantity"] == 6
    assert body["reagents"][0]["price_levels_used"] == [
        {"unit_price_copper": 100, "quantity_taken": 2, "subtotal_copper": 200},
        {"unit_price_copper": 125, "quantity_taken": 4, "subtotal_copper": 500},
    ]


@pytest.mark.parametrize(
    ("availability", "fulfilled", "subtotal", "formatted"),
    [("partial", 6, 700, "7s 0c"), ("unavailable", 0, 0, "0c")],
)
def test_incomplete_supply_has_no_total(
    client: TestClient,
    auctions: Mock,
    availability: str,
    fulfilled: int,
    subtotal: int,
    formatted: str,
) -> None:
    if availability == "unavailable":
        auctions.get_snapshot.return_value = normalize_commodity_auctions(
            [], fetched_at=SNAPSHOT_TIME, region="eu"
        )
    response = client.get(URL, params={"crafts": 4})
    assert response.status_code == 200
    body = response.json()
    row = body["reagents"][0]
    assert body["availability"] == row["availability"] == availability
    assert row["fulfilled_quantity"] == fulfilled
    assert row["missing_quantity"] == 8 - fulfilled
    assert body["known_subtotal_copper"] == row["known_subtotal_copper"] == subtotal
    assert body["formatted_known_subtotal"] == row["formatted_known_subtotal"] == formatted
    assert body["total_cost_copper"] is None
    assert body["formatted_total_cost"] is None
    assert body["auction_snapshot_fetched_at"] == "2026-07-16T12:15:00Z"


def test_no_reagents_skips_auctions(client: TestClient, professions: Mock, auctions: Mock) -> None:
    professions.get_recipe.return_value = replace(
        professions.get_recipe.return_value, reagents=(), crafted_quantity=None
    )
    response = client.get(URL)
    assert response.status_code == 200
    body = response.json()
    assert body["availability"] == "no_reagents"
    assert body["reagents"] == []
    assert body["crafted_quantity"] is None
    assert body["known_subtotal_copper"] == 0
    assert body["formatted_known_subtotal"] == "0c"
    assert body["total_cost_copper"] is None
    assert body["formatted_total_cost"] is None
    assert body["auction_snapshot_fetched_at"] is None
    auctions.get_snapshot.assert_not_awaited()


@pytest.mark.parametrize(
    ("recipe_id", "crafts"),
    [
        ("0", "1"),
        ("-1", "1"),
        ("bad", "1"),
        ("10", "0"),
        ("10", "-1"),
        ("10", "1.5"),
        ("10", "bad"),
    ],
)
def test_invalid_inputs_skip_both_services(
    client: TestClient, professions: Mock, auctions: Mock, recipe_id: str, crafts: str
) -> None:
    response = client.get(COST_PATH.format(recipe_id=recipe_id), params={"crafts": crafts})
    assert response.status_code == 422
    professions.get_recipe.assert_not_awaited()
    auctions.get_snapshot.assert_not_awaited()


@pytest.mark.parametrize(
    ("error", "status"),
    [(RecipeNotInCatalogueError, 404), (InvalidProfessionDataError, 502), *BLIZZARD_ERRORS],
)
def test_recipe_errors_are_sanitized_before_auction_lookup(
    client: TestClient, professions: Mock, auctions: Mock, error: type[Exception], status: int
) -> None:
    professions.get_recipe.side_effect = error("private upstream details")
    response = client.get(URL)
    assert response.status_code == status
    assert "private upstream details" not in response.text
    assert set(response.json()) == {"detail"}
    auctions.get_snapshot.assert_not_awaited()


@pytest.mark.parametrize(("error", "status"), BLIZZARD_ERRORS)
def test_auction_errors_are_sanitized_and_never_treated_as_missing_supply(
    client: TestClient, auctions: Mock, error: type[Exception], status: int
) -> None:
    auctions.get_snapshot.side_effect = error("private upstream details")
    response = client.get(URL)
    assert response.status_code == status
    assert "private upstream details" not in response.text
    assert set(response.json()) == {"detail"}


def test_openapi_documents_cost_parameters_and_nullable_fields(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    operation = schema["paths"][COST_PATH]["get"]
    params = {param["name"]: param for param in operation["parameters"]}
    assert params["recipe_id"]["required"]
    assert not params["crafts"]["required"]
    assert params["crafts"]["schema"]["default"] == 1
    for name in ("recipe_id", "crafts"):
        assert params[name]["schema"]["type"] == "integer"
        assert params[name]["schema"]["exclusiveMinimum"] == 0

    response = operation["responses"]["200"]["content"]["application/json"]["schema"]
    model = schema["components"]["schemas"][response["$ref"].split("/")[-1]]
    fields = model["properties"]
    assert set(fields["availability"]["enum"]) == {"full", "partial", "unavailable", "no_reagents"}
    for name in (
        "crafted_quantity",
        "total_cost_copper",
        "formatted_total_cost",
        "auction_snapshot_fetched_at",
    ):
        assert name in model["required"]
        assert {"type": "null"} in fields[name]["anyOf"]
    assert fields["known_subtotal_copper"]["type"] == "integer"
    assert fields["recipe_fetched_at"]["format"] == "date-time"
