"""Exercise conditional planning through both real caches and a synthetic client."""

from collections.abc import Iterator
from unittest.mock import AsyncMock, call

import pytest
from fastapi.testclient import TestClient

from app.clients.blizzard import BlizzardClient, CommodityAuctionsResponse
from app.domain import route_planner
from app.exceptions import (
    BlizzardAuthenticationError,
    BlizzardInvalidResponseError,
    BlizzardTimeoutError,
    BlizzardUpstreamError,
)
from app.main import create_app

BASE = "/api/professions/alchemy/midnight"
URL = f"{BASE}/levelling/route"
RULE = {"recipe_id": 10, "min_skill": 1, "max_skill": 2, "skill_gain": 1}
GOAL = {"current_skill": 1, "target_skill": 3, "rules": [RULE]}


def detail(recipe_id: int) -> dict[str, object]:
    return {
        "id": recipe_id,
        "name": f"Potion {recipe_id}",
        "reagents": []
        if recipe_id == 12
        else [{"reagent": {"id": 20, "name": "Herb"}, "quantity": 1}],
    }


@pytest.fixture
def blizzard() -> AsyncMock:
    client = AsyncMock(spec=BlizzardClient)
    client.region = "eu"
    client.get_profession_index.return_value = {"professions": [{"id": 1, "name": "Alchemy"}]}
    tier = {"id": 2, "name": "Midnight Alchemy"}
    client.get_profession.return_value = {"skill_tiers": [tier]}
    client.get_profession_skill_tier.return_value = {
        **tier,
        "minimum_skill_level": 1,
        "maximum_skill_level": 100,
        "categories": [
            {
                "name": "Potions",
                "recipes": [{"id": rid, "name": f"Potion {rid}"} for rid in (10, 11, 12)],
            }
        ],
    }
    client.get_recipe.side_effect = detail
    client.get_commodity_auctions.return_value = CommodityAuctionsResponse(
        auctions=[
            {"item": {"id": 20}, "quantity": 1, "unit_price": 200},
            {"item": {"id": 20}, "quantity": 1, "unit_price": 100},
        ]
    )
    return client


@pytest.fixture
def api(blizzard: AsyncMock) -> Iterator[TestClient]:
    with TestClient(create_app(blizzard_client=blizzard)) as client:
        yield client


def plan(api: TestClient, payload: dict[str, object]) -> dict:
    response = api.post(URL, json=payload)
    assert response.status_code == 200
    body = response.json()
    assert body["conditional"] is True
    assert body["rule_source"] == "user_supplied"
    assert body["scenario"] == payload
    assert body["region"] == "eu"
    assert body["skill_tier_id"] == 2
    assert body["catalogue_fetched_at"].endswith("Z")
    return body


def test_two_recipes_share_levels_and_cached_market_with_shopping_list(
    api: TestClient, blizzard: AsyncMock
) -> None:
    payload = {
        **GOAL,
        "rules": [{**RULE, "max_skill": 1}, {**RULE, "recipe_id": 11, "min_skill": 2}],
    }
    result = plan(api, payload)
    assert result["status"] == "optimal"
    assert result["steps"] == [
        {
            "recipe_id": 10,
            "recipe_name": "Potion 10",
            "skill_before": 1,
            "skill_after": 2,
            "cost_copper": 100,
        },
        {
            "recipe_id": 11,
            "recipe_name": "Potion 11",
            "skill_before": 2,
            "skill_after": 3,
            "cost_copper": 200,
        },
    ]
    assert result["total_crafts"] == 2
    assert result["total_cost_copper"] == 300
    assert result["formatted_total_cost"] == "3s 0c"
    assert result["recipes_without_reagents"] == []
    assert plan(api, payload) == result
    shopping = api.post(
        f"{BASE}/shopping-list", json={"recipes": [{"recipe_id": 11}, {"recipe_id": 10}]}
    ).json()
    assert result["shopping_list"] == shopping
    assert result["auction_snapshot_fetched_at"] == shopping["auction_snapshot_fetched_at"]
    assert blizzard.get_recipe.await_args_list == [call(10), call(11)]
    blizzard.get_profession_index.assert_awaited_once_with()
    blizzard.get_commodity_auctions.assert_awaited_once_with()
    # Caller assumptions must not leak into the separate evidence-only endpoint.
    actual = api.get(f"{BASE}/levelling?current_skill=1&target_skill=3").json()
    assert actual["estimated_crafts"] is None


def test_disjoint_intervals_load_one_detail_and_skip_irrelevant_ids(
    api: TestClient, blizzard: AsyncMock
) -> None:
    result = plan(
        api,
        {
            **GOAL,
            "rules": [
                {**RULE, "max_skill": 1},
                {**RULE, "min_skill": 2},
                {**RULE, "recipe_id": 11, "min_skill": 3, "max_skill": 9},
            ],
        },
    )
    assert result["status"] == "optimal"
    assert result["shopping_list"]["recipes"][0]["crafts"] == 2
    blizzard.get_recipe.assert_awaited_once_with(10)


def test_unreported_materials_do_not_compete_as_free_crafts(api: TestClient) -> None:
    result = plan(api, {**GOAL, "rules": [RULE, {**RULE, "recipe_id": 12, "skill_gain": 2}]})
    assert result["status"] == "optimal"
    assert result["recipes_without_reagents"] == [12]
    assert result["total_cost_copper"] == 300


def test_already_reached_needs_no_crafts(api: TestClient, blizzard: AsyncMock) -> None:
    result = plan(api, {**GOAL, "current_skill": 3, "rules": []})
    assert result["status"] == "target_reached"
    assert result["total_crafts"] == result["total_cost_copper"] == 0
    assert result["formatted_total_cost"] == "0c"
    assert result["steps"] == []
    assert result["shopping_list"] is result["auction_snapshot_fetched_at"] is None
    blizzard.get_recipe.assert_not_awaited()
    blizzard.get_commodity_auctions.assert_not_awaited()


@pytest.mark.parametrize(
    "status",
    [
        "missing_skill_bounds",
        "no_skill_path",
        "missing_reagents",
        "insufficient_supply",
        "search_limit_reached",
    ],
)
def test_incomplete_scenarios_never_claim_a_cost(
    api: TestClient, blizzard: AsyncMock, status: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = dict(GOAL)
    if status == "missing_skill_bounds":
        del blizzard.get_profession_skill_tier.return_value["maximum_skill_level"]
    elif status == "no_skill_path":
        payload["rules"] = [{**RULE, "min_skill": 2}]
    elif status == "missing_reagents":
        payload["rules"] = [{**RULE, "recipe_id": 12}]
    elif status == "insufficient_supply":
        payload["target_skill"] = 4
        payload["rules"] = [{**RULE, "max_skill": 3}]
    else:
        monkeypatch.setattr(route_planner, "MAX_SKILL_SPAN", 1)
    result = plan(api, payload)
    assert result["status"] == status
    assert result["steps"] == []
    assert result["shopping_list"] is result["total_crafts"] is None
    assert result["total_cost_copper"] is result["formatted_total_cost"] is None
    if status == "insufficient_supply":
        assert result["auction_snapshot_fetched_at"].endswith("Z")
    else:
        assert result["auction_snapshot_fetched_at"] is None
        blizzard.get_commodity_auctions.assert_not_awaited()
        if status != "missing_reagents":
            blizzard.get_recipe.assert_not_awaited()


@pytest.mark.parametrize(
    "changes",
    [
        {"current_skill": 4},
        {"current_skill": True},
        {"target_skill": "3"},
        {"rules": []},
        {"extra": 0},
        {"rules": [RULE, RULE]},
        {"rules": [RULE, {**RULE, "min_skill": 2, "max_skill": 3}]},
        {"rules": [RULE] * 129},
        *[
            {"rules": [{**RULE, k: v}]}
            for k, v in [
                ("recipe_id", 0),
                ("min_skill", -1),
                ("min_skill", 3),
                ("max_skill", 1.5),
                ("skill_gain", True),
                ("skill_gain", 0),
                ("skill_gain", -1),
                ("skill_gain", 1.0),
                ("chance", 0.5),
            ]
        ],
    ],
)
def test_invalid_assumptions_fail_before_external_calls(
    api: TestClient, blizzard: AsyncMock, changes: dict[str, object]
) -> None:
    assert api.post(URL, json={**GOAL, **changes}).status_code == 422
    blizzard.get_profession_index.assert_not_awaited()
    blizzard.get_recipe.assert_not_awaited()
    blizzard.get_commodity_auctions.assert_not_awaited()


@pytest.mark.parametrize(
    ("changes", "status", "field"),
    [
        ({"target_skill": 101}, 422, "target_skill"),
        ({"rules": [{**RULE, "min_skill": 0}]}, 422, "rules[0].min_skill"),
        ({"rules": [RULE, {**RULE, "min_skill": 3, "max_skill": 101}]}, 422, "rules[1].max_skill"),
        ({"rules": [RULE, {**RULE, "recipe_id": 99, "min_skill": 10, "max_skill": 20}]}, 404, None),
    ],
)
def test_validate_entire_scenario_against_catalogue(
    api: TestClient, blizzard: AsyncMock, changes: dict[str, object], status: int, field: str | None
) -> None:
    response = api.post(URL, json={**GOAL, **changes})
    assert response.status_code == status
    if field is not None:
        assert response.json()["detail"].startswith(field)
    blizzard.get_recipe.assert_not_awaited()
    blizzard.get_commodity_auctions.assert_not_awaited()


@pytest.mark.parametrize(
    ("source", "error", "status"),
    [
        ("get_profession_index", BlizzardAuthenticationError, 502),
        ("get_recipe", BlizzardInvalidResponseError, 502),
        ("get_recipe", BlizzardTimeoutError, 504),
        ("get_commodity_auctions", BlizzardUpstreamError, 502),
        ("get_commodity_auctions", BlizzardTimeoutError, 504),
    ],
)
def test_failures_are_sanitized_and_distinct_from_infeasible_routes(
    api: TestClient, blizzard: AsyncMock, source: str, error: type[Exception], status: int
) -> None:
    getattr(blizzard, source).side_effect = error("private details")
    result = api.post(URL, json=GOAL)
    assert result.status_code == status
    assert "private details" not in result.text
    assert set(result.json()) == {"detail"}
    if source != "get_commodity_auctions":
        blizzard.get_commodity_auctions.assert_not_awaited()


def test_openapi_exposes_conditional_contract(api: TestClient) -> None:
    schema = api.get("/openapi.json").json()
    operation = schema["paths"][URL]["post"]
    ref = operation["responses"]["200"]["content"]["application/json"]["schema"]["$ref"]
    response = schema["components"]["schemas"][ref.split("/")[-1]]
    assert response["properties"]["conditional"]["const"] is True
    assert response["properties"]["rule_source"]["const"] == "user_supplied"
    for field in (
        "shopping_list",
        "total_cost_copper",
        "formatted_total_cost",
        "total_crafts",
        "auction_snapshot_fetched_at",
    ):
        assert {"type": "null"} in response["properties"][field]["anyOf"]
