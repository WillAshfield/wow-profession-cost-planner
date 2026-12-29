"""Validate Midnight Alchemy goals without inferring skill gains from crafted output."""

from dataclasses import dataclass
from typing import Literal

from app.domain.professions import ProfessionCatalogue
from app.exceptions import InvalidSkillGoalError

LevellingStatus = Literal["missing_skill_bounds", "skill_up_data_unverified", "target_reached"]


@dataclass(frozen=True, slots=True)
class SkillGoal:
    """Omitting both levels requests only the available tier information."""

    current_skill: int | None = None
    target_skill: int | None = None

    def __post_init__(self) -> None:
        if self.current_skill is None and self.target_skill is None:
            return
        if self.current_skill is None or self.target_skill is None:
            raise InvalidSkillGoalError("Provide current_skill and target_skill together.")
        for level in (self.current_skill, self.target_skill):
            if type(level) is not int or level < 0:
                raise InvalidSkillGoalError("Skill levels must be non-negative integers.")
        if self.target_skill < self.current_skill:
            raise InvalidSkillGoalError("target_skill must be at least current_skill.")


@dataclass(frozen=True, slots=True)
class LevellingAssessment:
    status: LevellingStatus
    skill_points_needed: int | None

    @property
    def estimated_crafts(self) -> int | None:
        """No recipe has a verified skill gain model yet."""

        return 0 if self.status == "target_reached" else None


def assess_levelling(catalogue: ProfessionCatalogue, goal: SkillGoal) -> LevellingAssessment:
    """Validate against reported limits. A positive gap alone cannot determine crafts."""

    minimum, maximum = catalogue.minimum_skill_level, catalogue.maximum_skill_level
    current, target = goal.current_skill, goal.target_skill
    if minimum is not None and current is not None and current < minimum:
        raise InvalidSkillGoalError(f"current_skill must be at least {minimum} for this tier.")
    if maximum is not None and target is not None and target > maximum:
        raise InvalidSkillGoalError(f"target_skill must be at most {maximum} for this tier.")
    if minimum is None or maximum is None:
        return LevellingAssessment("missing_skill_bounds", None)
    if current is None or target is None:
        return LevellingAssessment("skill_up_data_unverified", None)
    if current == target:
        return LevellingAssessment("target_reached", 0)
    return LevellingAssessment("skill_up_data_unverified", target - current)
