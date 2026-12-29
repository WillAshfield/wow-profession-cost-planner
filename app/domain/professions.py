"""Framework-independent discovery and normalization of Blizzard profession data."""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from app.exceptions import (
    AmbiguousTargetProfessionError,
    AmbiguousTargetSkillTierError,
    InvalidProfessionDataError,
    TargetProfessionNotFoundError,
    TargetSkillTierNotFoundError,
)

TARGET_PROFESSION_NAME = "Alchemy"
TARGET_SKILL_TIER_NAME = "Midnight Alchemy"


def _is_positive_int(value: object) -> bool:
    return type(value) is int and value > 0


def _required_name(value: object, context: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InvalidProfessionDataError(f"Blizzard {context} is missing a valid name.")
    return value


def _name_key(value: str) -> str:
    return value.strip().casefold()


def _required_id(value: object, context: str) -> int:
    if not _is_positive_int(value):
        raise InvalidProfessionDataError(f"Blizzard {context} is missing a valid ID.")
    return value


def _collection(document: Mapping[str, object], key: str, context: str) -> Sequence[object]:
    value = document.get(key)
    if not isinstance(value, list):
        raise InvalidProfessionDataError(f"Blizzard {context} has an invalid {key} collection.")
    return value


@dataclass(frozen=True, slots=True)
class NamedReference:
    id: int
    name: str


@dataclass(frozen=True, slots=True)
class CategoryMembership:
    category_id: int | None
    category_name: str


@dataclass(frozen=True, slots=True)
class RecipeSummary:
    recipe_id: int
    recipe_name: str
    category_memberships: tuple[CategoryMembership, ...]


@dataclass(frozen=True, slots=True)
class ProfessionCategory:
    category_id: int | None
    category_name: str
    recipes: tuple[RecipeSummary, ...]


@dataclass(frozen=True, slots=True)
class ProfessionCatalogue:
    profession_id: int
    profession_name: str
    skill_tier_id: int
    skill_tier_name: str
    region: str
    categories: tuple[ProfessionCategory, ...]
    fetched_at: datetime
    minimum_skill_level: int | None = None
    maximum_skill_level: int | None = None

    def __post_init__(self) -> None:
        if self.fetched_at.tzinfo is None or self.fetched_at.utcoffset() is None:
            raise ValueError("fetched_at must be timezone-aware")
        minimum, maximum = self.minimum_skill_level, self.maximum_skill_level
        for level in (minimum, maximum):
            if level is not None and (type(level) is not int or level < 0):
                raise InvalidProfessionDataError("Blizzard returned an invalid skill level.")
        if minimum is not None and maximum is not None and minimum > maximum:
            raise InvalidProfessionDataError("Blizzard returned reversed skill tier bounds.")

    @property
    def recipe_ids(self) -> frozenset[int]:
        return frozenset(
            recipe.recipe_id for category in self.categories for recipe in category.recipes
        )

    @property
    def recipe_count(self) -> int:
        return len(self.recipe_ids)


@dataclass(frozen=True, slots=True)
class CraftedQuantity:
    value: int | None = None
    minimum: int | None = None
    maximum: int | None = None


@dataclass(frozen=True, slots=True)
class RecipeReagent:
    item_id: int
    item_name: str
    quantity: int


@dataclass(frozen=True, slots=True)
class RecipeDetail:
    recipe_id: int
    recipe_name: str
    description: str | None
    reagents: tuple[RecipeReagent, ...]
    crafted_quantity: CraftedQuantity | None
    region: str
    fetched_at: datetime

    def __post_init__(self) -> None:
        if self.fetched_at.tzinfo is None or self.fetched_at.utcoffset() is None:
            raise ValueError("fetched_at must be timezone-aware")


def _discover_exact(
    document: Mapping[str, object],
    *,
    collection_key: str,
    target_name: str,
    context: str,
    missing_error: type[Exception],
    ambiguous_error: type[Exception],
) -> NamedReference:
    matches: list[NamedReference] = []
    for raw_reference in _collection(document, collection_key, context):
        if not isinstance(raw_reference, Mapping):
            raise InvalidProfessionDataError(f"Blizzard {context} contains an invalid reference.")
        name = _required_name(raw_reference.get("name"), f"{context} reference")
        if _name_key(name) == _name_key(target_name):
            matches.append(
                NamedReference(
                    id=_required_id(raw_reference.get("id"), f"{context} reference"),
                    name=name,
                )
            )
    if not matches:
        raise missing_error(f"{target_name} was not found in Blizzard {context}.")
    if len(matches) > 1:
        raise ambiguous_error(f"Multiple {target_name} entries were found in Blizzard {context}.")
    return matches[0]


def discover_alchemy(document: Mapping[str, object]) -> NamedReference:
    return _discover_exact(
        document,
        collection_key="professions",
        target_name=TARGET_PROFESSION_NAME,
        context="profession index",
        missing_error=TargetProfessionNotFoundError,
        ambiguous_error=AmbiguousTargetProfessionError,
    )


def discover_midnight_alchemy(document: Mapping[str, object]) -> NamedReference:
    return _discover_exact(
        document,
        collection_key="skill_tiers",
        target_name=TARGET_SKILL_TIER_NAME,
        context="profession document",
        missing_error=TargetSkillTierNotFoundError,
        ambiguous_error=AmbiguousTargetSkillTierError,
    )


def normalize_catalogue(
    skill_tier_document: Mapping[str, object],
    *,
    profession: NamedReference,
    skill_tier: NamedReference,
    region: str,
    fetched_at: datetime,
) -> ProfessionCatalogue:
    """Build a deterministic immutable catalogue without retaining the raw response."""

    if fetched_at.tzinfo is None or fetched_at.utcoffset() is None:
        raise ValueError("fetched_at must be timezone-aware")
    document_id = _required_id(skill_tier_document.get("id"), "skill-tier document")
    document_name = _required_name(skill_tier_document.get("name"), "skill-tier document")
    if document_id != skill_tier.id or _name_key(document_name) != _name_key(skill_tier.name):
        raise InvalidProfessionDataError("Blizzard returned an unexpected skill-tier document.")

    category_rows: list[tuple[CategoryMembership, list[tuple[int, str]]]] = []
    names_by_recipe_id: dict[int, str] = {}
    memberships_by_recipe_id: dict[int, set[CategoryMembership]] = defaultdict(set)
    for raw_category in _collection(skill_tier_document, "categories", "skill-tier document"):
        if not isinstance(raw_category, Mapping):
            raise InvalidProfessionDataError(
                "Blizzard skill-tier document contains an invalid category."
            )
        category_name = _required_name(raw_category.get("name"), "recipe category")
        raw_category_id = raw_category.get("id")
        category_id = (
            None if raw_category_id is None else _required_id(raw_category_id, "recipe category")
        )
        membership = CategoryMembership(category_id=category_id, category_name=category_name)
        recipes: dict[int, str] = {}
        for raw_recipe in _collection(raw_category, "recipes", "recipe category"):
            if not isinstance(raw_recipe, Mapping):
                raise InvalidProfessionDataError(
                    "Blizzard recipe category contains an invalid recipe."
                )
            recipe_id = _required_id(raw_recipe.get("id"), "recipe reference")
            recipe_name = _required_name(raw_recipe.get("name"), "recipe reference")
            previous_name = names_by_recipe_id.get(recipe_id)
            if previous_name is not None and _name_key(previous_name) != _name_key(recipe_name):
                raise InvalidProfessionDataError(
                    "Blizzard returned conflicting names for one recipe ID."
                )
            names_by_recipe_id[recipe_id] = recipe_name
            recipes[recipe_id] = recipe_name
            memberships_by_recipe_id[recipe_id].add(membership)
        category_rows.append((membership, list(recipes.items())))

    summaries = {
        recipe_id: RecipeSummary(
            recipe_id=recipe_id,
            recipe_name=recipe_name,
            category_memberships=tuple(
                sorted(
                    memberships_by_recipe_id[recipe_id],
                    key=lambda value: (_name_key(value.category_name), value.category_id or 0),
                )
            ),
        )
        for recipe_id, recipe_name in names_by_recipe_id.items()
    }
    categories = tuple(
        ProfessionCategory(
            category_id=membership.category_id,
            category_name=membership.category_name,
            recipes=tuple(
                summaries[recipe_id]
                for recipe_id, _ in sorted(
                    recipes,
                    key=lambda value: (_name_key(value[1]), value[0]),
                )
            ),
        )
        for membership, recipes in sorted(
            category_rows,
            key=lambda value: (
                _name_key(value[0].category_name),
                value[0].category_id or 0,
                tuple(sorted((_name_key(name), recipe_id) for recipe_id, name in value[1])),
            ),
        )
    )
    return ProfessionCatalogue(
        profession_id=profession.id,
        profession_name=profession.name,
        skill_tier_id=skill_tier.id,
        skill_tier_name=skill_tier.name,
        region=region,
        categories=categories,
        fetched_at=fetched_at.astimezone(UTC),
        minimum_skill_level=skill_tier_document.get("minimum_skill_level"),
        maximum_skill_level=skill_tier_document.get("maximum_skill_level"),
    )


def _normalize_crafted_quantity(value: object) -> CraftedQuantity | None:
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise InvalidProfessionDataError("Blizzard recipe has an invalid crafted quantity.")
    normalized: dict[str, int | None] = {"value": None, "minimum": None, "maximum": None}
    for key in normalized:
        supplied = value.get(key)
        if supplied is not None:
            normalized[key] = _required_id(supplied, "recipe crafted quantity")
    if all(quantity is None for quantity in normalized.values()):
        raise InvalidProfessionDataError("Blizzard recipe has an unknown crafted quantity shape.")
    if normalized["value"] is not None and (
        normalized["minimum"] is not None or normalized["maximum"] is not None
    ):
        raise InvalidProfessionDataError("Blizzard recipe has conflicting crafted quantity fields.")
    minimum = normalized["minimum"]
    maximum = normalized["maximum"]
    if minimum is not None and maximum is not None and minimum > maximum:
        raise InvalidProfessionDataError("Blizzard recipe has invalid crafted quantity bounds.")
    return CraftedQuantity(**normalized)


def normalize_recipe(
    document: Mapping[str, object],
    *,
    expected_recipe_id: int,
    region: str,
    fetched_at: datetime,
) -> RecipeDetail:
    """Normalize one recipe and combine semantically duplicate reagent rows."""

    if fetched_at.tzinfo is None or fetched_at.utcoffset() is None:
        raise ValueError("fetched_at must be timezone-aware")
    recipe_id = _required_id(document.get("id"), "recipe document")
    if recipe_id != expected_recipe_id:
        raise InvalidProfessionDataError("Blizzard returned an unexpected recipe document.")
    recipe_name = _required_name(document.get("name"), "recipe document")
    raw_description = document.get("description")
    if raw_description is not None and not isinstance(raw_description, str):
        raise InvalidProfessionDataError("Blizzard recipe has an invalid description.")
    description = raw_description.strip() or None if isinstance(raw_description, str) else None

    raw_reagents = document.get("reagents", [])
    if not isinstance(raw_reagents, list):
        raise InvalidProfessionDataError("Blizzard recipe has an invalid reagents collection.")
    quantities: dict[int, int] = defaultdict(int)
    names: dict[int, str] = {}
    for raw_row in raw_reagents:
        if not isinstance(raw_row, Mapping) or not isinstance(raw_row.get("reagent"), Mapping):
            raise InvalidProfessionDataError("Blizzard recipe contains an invalid reagent.")
        raw_reagent = raw_row["reagent"]
        item_id = _required_id(raw_reagent.get("id"), "recipe reagent")
        item_name = _required_name(raw_reagent.get("name"), "recipe reagent")
        quantity = _required_id(raw_row.get("quantity"), "recipe reagent quantity")
        previous_name = names.get(item_id)
        if previous_name is not None and _name_key(previous_name) != _name_key(item_name):
            raise InvalidProfessionDataError(
                "Blizzard returned conflicting names for one reagent ID."
            )
        names[item_id] = item_name
        quantities[item_id] += quantity

    reagents = tuple(
        RecipeReagent(item_id=item_id, item_name=names[item_id], quantity=quantity)
        for item_id, quantity in sorted(
            quantities.items(),
            key=lambda value: (_name_key(names[value[0]]), value[0]),
        )
    )
    return RecipeDetail(
        recipe_id=recipe_id,
        recipe_name=recipe_name,
        description=description,
        reagents=reagents,
        crafted_quantity=_normalize_crafted_quantity(document.get("crafted_quantity")),
        region=region,
        fetched_at=fetched_at.astimezone(UTC),
    )
