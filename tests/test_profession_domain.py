"""Discovery and immutable profession/recipe normalization tests."""

from datetime import UTC, datetime

import pytest

from app.domain.professions import (
    NamedReference,
    discover_alchemy,
    discover_midnight_alchemy,
    normalize_catalogue,
    normalize_recipe,
)
from app.exceptions import (
    AmbiguousTargetProfessionError,
    AmbiguousTargetSkillTierError,
    InvalidProfessionDataError,
    TargetProfessionNotFoundError,
    TargetSkillTierNotFoundError,
)

NOW = datetime(2026, 7, 16, 12, 0, tzinfo=UTC)
PROFESSION = NamedReference(id=171, name="Alchemy")
TIER = NamedReference(id=3000, name="Midnight Alchemy")


@pytest.mark.parametrize("name", ["Alchemy", "aLcHeMy", "  Alchemy  "])
def test_discovers_exact_normalized_alchemy(name: str) -> None:
    result = discover_alchemy({"professions": [{"id": 171, "name": name}]})
    assert result == NamedReference(id=171, name=name)


def test_partial_alchemy_name_does_not_match() -> None:
    with pytest.raises(TargetProfessionNotFoundError):
        discover_alchemy({"professions": [{"id": 171, "name": "Ancient Alchemy"}]})


def test_missing_and_ambiguous_alchemy_are_distinct_errors() -> None:
    with pytest.raises(TargetProfessionNotFoundError):
        discover_alchemy({"professions": []})
    with pytest.raises(AmbiguousTargetProfessionError):
        discover_alchemy(
            {"professions": [{"id": 1, "name": "Alchemy"}, {"id": 2, "name": "alchemy"}]}
        )


@pytest.mark.parametrize("name", ["Midnight Alchemy", "MIDNIGHT ALCHEMY", " Midnight Alchemy "])
def test_discovers_exact_normalized_midnight_tier_and_ignores_older_tiers(name: str) -> None:
    result = discover_midnight_alchemy(
        {
            "skill_tiers": [
                {"id": 1, "name": "Classic Alchemy"},
                {"id": 2, "name": name},
                {"id": 3, "name": "Khaz Algar Alchemy"},
            ]
        }
    )
    assert result == NamedReference(id=2, name=name)


def test_missing_and_ambiguous_midnight_tier_are_distinct_errors() -> None:
    with pytest.raises(TargetSkillTierNotFoundError):
        discover_midnight_alchemy({"skill_tiers": [{"id": 1, "name": "Classic Alchemy"}]})
    with pytest.raises(AmbiguousTargetSkillTierError):
        discover_midnight_alchemy(
            {
                "skill_tiers": [
                    {"id": 1, "name": "Midnight Alchemy"},
                    {"id": 2, "name": "midnight alchemy"},
                ]
            }
        )


def catalogue_document() -> dict[str, object]:
    return {
        "id": 3000,
        "name": "Midnight Alchemy",
        "categories": [
            {
                "id": 20,
                "name": "Potions",
                "recipes": [
                    {"id": 12, "name": "Zesty Potion"},
                    {"id": 10, "name": "Shared Recipe"},
                    {"id": 12, "name": "Zesty Potion"},
                ],
            },
            {
                "name": "Basics",
                "recipes": [
                    {"id": 11, "name": "Basic Flask"},
                    {"id": 10, "name": "Shared Recipe"},
                ],
            },
            {"name": "Empty", "recipes": []},
        ],
    }


def test_catalogue_is_deterministic_deduplicated_and_preserves_memberships() -> None:
    catalogue = normalize_catalogue(
        catalogue_document(),
        profession=PROFESSION,
        skill_tier=TIER,
        region="eu",
        fetched_at=NOW,
    )
    assert [category.category_name for category in catalogue.categories] == [
        "Basics",
        "Empty",
        "Potions",
    ]
    assert catalogue.recipe_count == 3
    basics = catalogue.categories[0]
    assert [recipe.recipe_name for recipe in basics.recipes] == ["Basic Flask", "Shared Recipe"]
    shared = basics.recipes[1]
    assert [membership.category_name for membership in shared.category_memberships] == [
        "Basics",
        "Potions",
    ]
    potions = catalogue.categories[2]
    assert [recipe.recipe_id for recipe in potions.recipes] == [10, 12]
    assert catalogue.fetched_at == NOW
    assert not hasattr(catalogue, "raw_document")


def test_empty_catalogue_is_valid_and_has_zero_unique_recipes() -> None:
    catalogue = normalize_catalogue(
        {"id": 3000, "name": "Midnight Alchemy", "categories": []},
        profession=PROFESSION,
        skill_tier=TIER,
        region="eu",
        fetched_at=NOW,
    )
    assert catalogue.categories == ()
    assert catalogue.recipe_count == 0


@pytest.mark.parametrize(
    "document",
    [
        {"id": 3000, "name": "Midnight Alchemy", "categories": [{}]},
        {
            "id": 3000,
            "name": "Midnight Alchemy",
            "categories": [{"name": "Potions", "recipes": [{"name": "No ID"}]}],
        },
        {
            "id": 3000,
            "name": "Midnight Alchemy",
            "categories": [{"name": "Potions", "recipes": [{"id": 1}]}],
        },
    ],
)
def test_catalogue_rejects_missing_required_fields(document: dict[str, object]) -> None:
    with pytest.raises(InvalidProfessionDataError):
        normalize_catalogue(
            document,
            profession=PROFESSION,
            skill_tier=TIER,
            region="eu",
            fetched_at=NOW,
        )


def recipe_document(**updates: object) -> dict[str, object]:
    document: dict[str, object] = {
        "id": 10,
        "name": "Shared Recipe",
        "description": "Makes something.",
        "reagents": [
            {"reagent": {"id": 200, "name": "Z Herb"}, "quantity": 2},
            {"reagent": {"id": 100, "name": "A Vial"}, "quantity": 1},
            {"reagent": {"id": 200, "name": "Z Herb"}, "quantity": 3},
        ],
    }
    document.update(updates)
    return document


def test_recipe_normalizes_sorts_and_combines_duplicate_reagents() -> None:
    recipe = normalize_recipe(recipe_document(), expected_recipe_id=10, region="eu", fetched_at=NOW)
    assert [(row.item_id, row.item_name, row.quantity) for row in recipe.reagents] == [
        (100, "A Vial", 1),
        (200, "Z Herb", 5),
    ]
    assert recipe.description == "Makes something."
    assert recipe.crafted_quantity is None


@pytest.mark.parametrize("description", [None, "", "   "])
def test_recipe_allows_missing_description_and_no_reagents(description: object) -> None:
    recipe = normalize_recipe(
        recipe_document(description=description, reagents=[]),
        expected_recipe_id=10,
        region="eu",
        fetched_at=NOW,
    )
    assert recipe.description is None
    assert recipe.reagents == ()


@pytest.mark.parametrize(
    ("crafted_quantity", "expected"),
    [
        ({"value": 5}, (5, None, None)),
        ({"minimum": 2, "maximum": 4}, (None, 2, 4)),
    ],
)
def test_recipe_preserves_observed_crafted_quantity_shapes(
    crafted_quantity: dict[str, int], expected: tuple[int | None, int | None, int | None]
) -> None:
    recipe = normalize_recipe(
        recipe_document(crafted_quantity=crafted_quantity),
        expected_recipe_id=10,
        region="eu",
        fetched_at=NOW,
    )
    assert recipe.crafted_quantity is not None
    assert (
        recipe.crafted_quantity.value,
        recipe.crafted_quantity.minimum,
        recipe.crafted_quantity.maximum,
    ) == expected


@pytest.mark.parametrize(
    "document",
    [
        {"name": "Missing ID"},
        {"id": 10},
        recipe_document(reagents=[{"reagent": {"id": 0, "name": "Bad"}, "quantity": 1}]),
        recipe_document(reagents=[{"reagent": {"id": 1, "name": "Bad"}, "quantity": 0}]),
        recipe_document(reagents=[{"reagent": {"id": 1, "name": "Bad"}, "quantity": -1}]),
    ],
)
def test_recipe_rejects_missing_fields_and_invalid_reagents(document: dict[str, object]) -> None:
    with pytest.raises(InvalidProfessionDataError):
        normalize_recipe(document, expected_recipe_id=10, region="eu", fetched_at=NOW)


def test_recipe_supports_large_integer_quantities() -> None:
    recipe = normalize_recipe(
        recipe_document(reagents=[{"reagent": {"id": 1, "name": "Bulk"}, "quantity": 10**30}]),
        expected_recipe_id=10,
        region="eu",
        fetched_at=NOW,
    )
    assert recipe.reagents[0].quantity == 10**30
