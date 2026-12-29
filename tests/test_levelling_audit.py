"""Survey synthetic tier and recipe documents without inferring skill gains."""

from dataclasses import asdict
from datetime import UTC
from unittest.mock import AsyncMock, call

import pytest

from app.clients.blizzard import BlizzardClient
from app.domain.levelling_audit import recipe_needs_review, tier_needs_review
from app.exceptions import BlizzardTimeoutError, InvalidProfessionDataError
from app.services.levelling_audit import audit_levelling


def recipe(recipe_id: int) -> dict[str, object]:
    return {
        "id": recipe_id,
        "name": f"Potion {recipe_id}",
        "description": "Synthetic description",
        "media": {"id": 81, "key": {"href": "synthetic-link"}},
        "reagents": [{"reagent": {"id": 82, "name": "Herb"}, "quantity": 2}],
        "crafted_quantity": {"minimum": 3, "maximum": 5},
        "modified_crafting_slots": [
            {"display_order": 1, "slot_type": {"id": 83, "name": "Optional"}}
        ],
    }


@pytest.fixture
def client() -> AsyncMock:
    client = AsyncMock(spec=BlizzardClient)
    client.region = "eu"
    client.get_profession_index.return_value = {"professions": [{"id": 7, "name": "Alchemy"}]}
    tier = {"id": 8, "name": "Midnight Alchemy"}
    client.get_profession.return_value = {"skill_tiers": [tier]}
    references = [{"id": i, "name": f"Potion {i}"} for i in (13, 10, 11)]
    client.get_profession_skill_tier.return_value = {
        **tier,
        "minimum_skill_level": 0,
        "maximum_skill_level": 137,
        "categories": [
            {"name": "Potions", "recipes": references},
            {"name": "Basics", "recipes": references[:1]},
        ],
    }
    client.get_recipe.side_effect = recipe
    return client


@pytest.mark.asyncio
async def test_audit_checks_unique_catalogue_ids_without_exposing_or_inferring_data(
    client: AsyncMock,
) -> None:
    report = await audit_levelling(client)
    client.get_profession_index.assert_awaited_once_with()
    client.get_profession.assert_awaited_once_with(7)
    client.get_profession_skill_tier.assert_awaited_once_with(7, 8)
    assert client.get_recipe.await_args_list == [call(10), call(11), call(13)]
    client.get_commodity_auctions.assert_not_awaited()
    assert report.fetched_at.tzinfo is UTC
    assert asdict(report) == {
        "region": "eu",
        "profession_id": 7,
        "skill_tier_id": 8,
        "minimum_skill_level": 0,
        "maximum_skill_level": 137,
        "recipes_checked": 3,
        "tier_requires_review": False,
        "recipe_ids_requiring_review": (),
        "status": "skill_up_data_unverified",
        "fetched_at": report.fetched_at,
    }
    assert not report.requires_review


@pytest.mark.asyncio
async def test_changed_nested_fields_and_types_report_only_affected_ids(client: AsyncMock) -> None:
    extra = {"modified_crafting_slots": [{"slot_type": {"new_field": "unreviewed value"}}]}
    changed = {"media": {"id": True}}
    assert recipe_needs_review(extra)
    assert recipe_needs_review(changed)
    client.get_recipe.side_effect = [recipe(10) | extra, recipe(11), recipe(13) | changed]
    report = await audit_levelling(client)
    assert report.requires_review
    assert report.recipe_ids_requiring_review == (10, 13)
    assert not report.tier_requires_review
    assert report.status == "skill_up_data_unverified"
    assert "unreviewed value" not in repr(report)


@pytest.mark.asyncio
async def test_changed_tier_reference_flags_tier_separately(client: AsyncMock) -> None:
    document = client.get_profession_skill_tier.return_value
    document["categories"][0]["recipes"][1]["new_field"] = 42
    assert tier_needs_review(document)
    report = await audit_levelling(client)
    assert report.requires_review
    assert report.tier_requires_review
    assert report.recipe_ids_requiring_review == ()


@pytest.mark.asyncio
async def test_empty_catalogue_requires_review(client: AsyncMock) -> None:
    client.get_profession_skill_tier.return_value["categories"] = []
    report = await audit_levelling(client)
    assert report.requires_review
    assert report.recipes_checked == 0
    client.get_recipe.assert_not_awaited()


@pytest.mark.asyncio
async def test_missing_bound_requires_review_even_when_all_fields_are_known(
    client: AsyncMock,
) -> None:
    del client.get_profession_skill_tier.return_value["maximum_skill_level"]
    report = await audit_levelling(client)
    assert report.requires_review
    assert report.status == "missing_skill_bounds"
    assert report.maximum_skill_level is None
    assert report.recipes_checked == 3
    assert not report.tier_requires_review


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("second", "error"),
    [(recipe(99), InvalidProfessionDataError), (BlizzardTimeoutError(), BlizzardTimeoutError)],
)
async def test_mismatched_recipe_or_failed_fetch_aborts_the_survey(
    client: AsyncMock, second: object, error: type[Exception]
) -> None:
    client.get_recipe.side_effect = [recipe(10), second, recipe(13)]
    with pytest.raises(error):
        await audit_levelling(client)
    assert client.get_recipe.await_args_list == [call(10), call(11)]
    client.get_commodity_auctions.assert_not_awaited()
