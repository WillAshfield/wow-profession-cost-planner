"""Explicit, read-only survey of the current skill tier and its recipe documents."""

from dataclasses import dataclass
from datetime import UTC, datetime

from app.clients.blizzard import BlizzardClient
from app.domain.levelling import LevellingStatus, SkillGoal, assess_levelling
from app.domain.levelling_audit import recipe_needs_review, tier_needs_review
from app.domain.professions import normalize_catalogue, normalize_recipe
from app.services.profession_data import fetch_midnight_tier


@dataclass(frozen=True, slots=True)
class LevellingAudit:
    region: str
    profession_id: int
    skill_tier_id: int
    minimum_skill_level: int | None
    maximum_skill_level: int | None
    recipes_checked: int
    tier_requires_review: bool
    recipe_ids_requiring_review: tuple[int, ...]
    status: LevellingStatus
    fetched_at: datetime

    @property
    def requires_review(self) -> bool:
        return (
            self.tier_requires_review
            or bool(self.recipe_ids_requiring_review)
            or not self.recipes_checked
            or self.status == "missing_skill_bounds"
        )


async def audit_levelling(client: BlizzardClient) -> LevellingAudit:
    """Inspect each catalogue ID once. An upstream failure aborts the entire report."""

    profession, tier, document = await fetch_midnight_tier(client)
    catalogue = normalize_catalogue(
        document,
        profession=profession,
        skill_tier=tier,
        region=client.region,
        fetched_at=datetime.now(UTC),
    )
    review_ids = []
    ids = sorted(catalogue.recipe_ids)
    for recipe_id in ids:
        recipe = await client.get_recipe(recipe_id)
        normalize_recipe(
            recipe, expected_recipe_id=recipe_id, region=client.region, fetched_at=datetime.now(UTC)
        )
        if recipe_needs_review(recipe):
            review_ids.append(recipe_id)

    return LevellingAudit(
        region=catalogue.region,
        profession_id=profession.id,
        skill_tier_id=tier.id,
        minimum_skill_level=catalogue.minimum_skill_level,
        maximum_skill_level=catalogue.maximum_skill_level,
        recipes_checked=len(ids),
        tier_requires_review=tier_needs_review(document),
        recipe_ids_requiring_review=tuple(review_ids),
        status=assess_levelling(catalogue, SkillGoal()).status,
        fetched_at=catalogue.fetched_at,
    )
