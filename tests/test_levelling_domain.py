"""Skill goals and tier bounds from synthetic profession data."""

from datetime import UTC, datetime

import pytest

from app.domain.levelling import SkillGoal, assess_levelling
from app.domain.professions import NamedReference, ProfessionCatalogue, normalize_catalogue
from app.exceptions import InvalidProfessionDataError, InvalidSkillGoalError


def catalogue(**bounds: object) -> ProfessionCatalogue:
    tier = NamedReference(id=20, name="Midnight Alchemy")
    return normalize_catalogue(
        {"id": tier.id, "name": tier.name, "categories": [], **bounds},
        profession=NamedReference(id=10, name="Alchemy"),
        skill_tier=tier,
        region="eu",
        fetched_at=datetime(2026, 7, 16, tzinfo=UTC),
    )


@pytest.mark.parametrize(
    "bounds",
    [
        {},
        {"minimum_skill_level": None, "maximum_skill_level": None},
        {"minimum_skill_level": 0},
        {"maximum_skill_level": 137},
    ],
)
def test_incomplete_bounds_preserve_known_values_and_prevent_estimates(
    bounds: dict[str, int | None],
) -> None:
    data = catalogue(**bounds)
    assert data.minimum_skill_level == bounds.get("minimum_skill_level")
    assert data.maximum_skill_level == bounds.get("maximum_skill_level")

    assessment = assess_levelling(data, SkillGoal(23, 41))
    assert assessment.status == "missing_skill_bounds"
    assert assessment.skill_points_needed is None
    assert assessment.estimated_crafts is None


@pytest.mark.parametrize("field", ["minimum_skill_level", "maximum_skill_level"])
@pytest.mark.parametrize("invalid", [-1, True, 5.0, "6"])
def test_malformed_skill_bounds_are_rejected(field: str, invalid: object) -> None:
    with pytest.raises(InvalidProfessionDataError):
        catalogue(**{field: invalid})


def test_reversed_skill_bounds_are_rejected() -> None:
    with pytest.raises(InvalidProfessionDataError):
        catalogue(minimum_skill_level=9, maximum_skill_level=8)


@pytest.mark.parametrize(
    ("current", "target"),
    [(0, None), (None, 0), (-1, 4), (0, -1), (False, 4), (0, True), (2.0, 4), (2, "4"), (3, 2)],
)
def test_invalid_skill_goals_are_rejected(current: object, target: object) -> None:
    with pytest.raises(InvalidSkillGoalError):
        SkillGoal(current, target)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("goal", "points"), [(SkillGoal(), None), (SkillGoal(7, 137), 130), (SkillGoal(38, 42), 4)]
)
def test_skill_gap_does_not_establish_a_craft_count(goal: SkillGoal, points: int | None) -> None:
    data = catalogue(minimum_skill_level=7, maximum_skill_level=137)
    assert (data.minimum_skill_level, data.maximum_skill_level) == (7, 137)

    assessment = assess_levelling(data, goal)
    assert assessment.status == "skill_up_data_unverified"
    assert assessment.skill_points_needed == points
    assert assessment.estimated_crafts is None


@pytest.mark.parametrize(("maximum", "skill"), [(137, 0), (137, 137), (0, 0)])
def test_reached_goal_at_either_bound_requires_no_crafts(maximum: int, skill: int) -> None:
    data = catalogue(minimum_skill_level=0, maximum_skill_level=maximum)
    assessment = assess_levelling(data, SkillGoal(skill, skill))

    assert assessment.status == "target_reached"
    assert assessment.skill_points_needed == 0
    assert assessment.estimated_crafts == 0


@pytest.mark.parametrize(
    ("minimum", "maximum", "goal"),
    [
        (7, 137, SkillGoal(6, 42)),
        (7, 137, SkillGoal(42, 138)),
        (7, 137, SkillGoal(138, 138)),
        (7, None, SkillGoal(6, 42)),
        (None, 137, SkillGoal(42, 138)),
    ],
)
def test_goals_must_respect_each_known_bound(
    minimum: int | None, maximum: int | None, goal: SkillGoal
) -> None:
    data = catalogue(minimum_skill_level=minimum, maximum_skill_level=maximum)
    with pytest.raises(InvalidSkillGoalError):
        assess_levelling(data, goal)
