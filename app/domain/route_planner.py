"""Exact, conditional route search over skill levels and shared commodity demand."""

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from functools import lru_cache
from typing import Literal

from app.domain.auctions import AuctionSnapshot, calculate_purchase_quote
from app.domain.currency import format_copper
from app.domain.levelling import SkillGoal, assess_levelling
from app.domain.professions import ProfessionCatalogue, RecipeDetail
from app.domain.shopping_list import ShoppingList, aggregate_requirements
from app.exceptions import InvalidSkillGoalError, RecipeNotInCatalogueError

MAX_RULES = 128
MAX_SKILL_SPAN = 500
MAX_TRANSITIONS = 50_000
type Demand = tuple[tuple[int, int], ...]
RouteStatus = Literal[
    "optimal",
    "target_reached",
    "missing_skill_bounds",
    "no_skill_path",
    "missing_reagents",
    "insufficient_supply",
    "search_limit_reached",
]


@dataclass(frozen=True, slots=True, order=True)
class SkillRule:
    """User assumption for one craft started inside an inclusive skill interval."""

    recipe_id: int
    min_skill: int
    max_skill: int
    skill_gain: int

    def __post_init__(self) -> None:
        if any(
            type(n) is not int
            for n in (self.recipe_id, self.min_skill, self.max_skill, self.skill_gain)
        ):
            raise InvalidSkillGoalError("Skill rule values must be integers.")
        if self.recipe_id <= 0 or self.skill_gain <= 0:
            raise InvalidSkillGoalError("Recipe IDs and skill gains must be positive.")
        if self.min_skill < 0 or self.min_skill > self.max_skill:
            raise InvalidSkillGoalError("Invalid skill interval.")


@dataclass(frozen=True, slots=True)
class RouteScenario:
    current_skill: int
    target_skill: int
    rules: tuple[SkillRule, ...]

    def __post_init__(self) -> None:
        if self.current_skill is None or self.target_skill is None:
            raise InvalidSkillGoalError("A route requires current_skill and target_skill.")
        SkillGoal(self.current_skill, self.target_skill)
        if not self.rules and self.current_skill != self.target_skill:
            raise InvalidSkillGoalError("Supply skill rules for a positive skill gap.")
        if len(self.rules) > MAX_RULES:
            raise InvalidSkillGoalError(f"Supply at most {MAX_RULES} skill rules.")
        previous = None
        for rule in sorted(self.rules):
            if (
                previous is not None
                and previous.recipe_id == rule.recipe_id
                and previous.max_skill >= rule.min_skill
            ):
                raise InvalidSkillGoalError("Skill intervals for the same recipe must not overlap.")
            previous = rule


@dataclass(frozen=True, slots=True)
class RouteStep:
    recipe_id: int
    recipe_name: str
    skill_before: int
    skill_after: int
    cost_copper: int


@dataclass(frozen=True, slots=True)
class RouteResult:
    scenario: RouteScenario
    region: str
    skill_tier_id: int
    catalogue_fetched_at: datetime
    status: RouteStatus
    conditional: Literal[True] = field(default=True, init=False)
    rule_source: Literal["user_supplied"] = field(default="user_supplied", init=False)
    recipes_without_reagents: tuple[int, ...] = ()
    auction_snapshot_fetched_at: datetime | None = None
    steps: tuple[RouteStep, ...] = ()
    shopping_list: ShoppingList | None = None

    @property
    def total_crafts(self) -> int | None:
        return len(self.steps) if self.status in ("optimal", "target_reached") else None

    @property
    def total_cost_copper(self) -> int | None:
        if self.status == "target_reached":
            return 0
        return self.shopping_list.total_cost_copper if self.shopping_list else None

    @property
    def formatted_total_cost(self) -> str | None:
        cost = self.total_cost_copper
        return format_copper(cost) if cost is not None else None


def validate_scenario(
    scenario: RouteScenario, catalogue: ProfessionCatalogue
) -> RouteResult | None:
    """Validate every rule before loading any details, including unreachable rules."""

    goal = SkillGoal(scenario.current_skill, scenario.target_skill)
    assessment = assess_levelling(catalogue, goal)
    ids = catalogue.recipe_ids
    minimum, maximum = catalogue.minimum_skill_level, catalogue.maximum_skill_level
    for index, rule in enumerate(scenario.rules):
        if rule.recipe_id not in ids:
            raise RecipeNotInCatalogueError("Unknown Midnight Alchemy recipe.")
        if minimum is not None and rule.min_skill < minimum:
            raise InvalidSkillGoalError(f"rules[{index}].min_skill must be at least {minimum}.")
        if maximum is not None and rule.max_skill > maximum:
            raise InvalidSkillGoalError(f"rules[{index}].max_skill must be at most {maximum}.")
    if assessment.status in ("missing_skill_bounds", "target_reached"):
        status = assessment.status
    elif scenario.target_skill - scenario.current_skill > MAX_SKILL_SPAN:
        status = "search_limit_reached"
    else:
        return None
    return RouteResult(
        scenario, catalogue.region, catalogue.skill_tier_id, catalogue.fetched_at, status
    )


def skill_paths(
    scenario: RouteScenario, *, exclude: tuple[int, ...] = ()
) -> dict[int, tuple[SkillRule, ...]]:
    """Keep only crafts reachable from the start that can also lead to the goal."""

    start, target = scenario.current_skill, scenario.target_skill
    rules = [rule for rule in sorted(scenario.rules) if rule.recipe_id not in exclude]
    paths = {}
    for skill in range(target - 1, start - 1, -1):
        choices = tuple(
            rule
            for rule in rules
            if rule.min_skill <= skill <= rule.max_skill
            and (skill + rule.skill_gain >= target or skill + rule.skill_gain in paths)
        )
        if choices:
            paths[skill] = choices
    reachable = {start}
    result = {}
    for skill in sorted(paths):
        if skill in reachable:
            result[skill] = paths[skill]
            reachable.update(skill + rule.skill_gain for rule in paths[skill])
    return result


@dataclass(frozen=True, slots=True)
class _Path:
    cost: int = 0
    steps: tuple[RouteStep, ...] = ()

    def key(self) -> tuple[int, int, tuple[int, ...]]:
        return self.cost, len(self.steps), tuple(step.recipe_id for step in self.steps)


def optimise_route(
    *,
    scenario: RouteScenario,
    catalogue: ProfessionCatalogue,
    paths: Mapping[int, tuple[SkillRule, ...]],
    recipes: Mapping[int, RecipeDetail],
    snapshot: AuctionSnapshot,
    excluded: tuple[int, ...],
) -> RouteResult:
    """Search a validated scenario. Equal skill alone cannot identify equivalent paths."""

    if snapshot.region != catalogue.region or catalogue.maximum_skill_level is None:
        raise ValueError("A matching regional snapshot and skill cap are required.")
    result = RouteResult(
        scenario,
        catalogue.region,
        catalogue.skill_tier_id,
        catalogue.fetched_at,
        status="insufficient_supply",
        recipes_without_reagents=excluded,
        auction_snapshot_fetched_at=snapshot.fetched_at,
    )
    start, target = scenario.current_skill, scenario.target_skill
    # Every craft advances at least one point. If the cheapest level covers even
    # the largest possible demand, earlier purchases cannot affect its future cost.
    last_use: dict[int, int] = {}
    max_per_craft: dict[int, int] = {}
    for skill, choices in paths.items():
        for rule in choices:
            for row in recipes[rule.recipe_id].reagents:
                item = row.item_id
                last_use[item] = max(last_use.get(item, skill), skill)
                max_per_craft[item] = max(row.quantity, max_per_craft.get(item, 0))
    tracked = {
        item
        for item, quantity in max_per_craft.items()
        if (levels := snapshot.price_levels_for(item))
        and levels[0].total_quantity < quantity * (target - start)
    }

    @lru_cache(maxsize=4096)
    def cost(item_id: int, quantity: int) -> int | None:
        if quantity == 0:
            return 0
        quote = calculate_purchase_quote(
            item_id=item_id,
            requested_quantity=quantity,
            price_levels=snapshot.price_levels_for(item_id),
            fetched_at=snapshot.fetched_at,
            region=snapshot.region,
        )
        return quote.total_cost_copper if quote.availability == "full" else None

    def advance(
        path: _Path, used: Demand, rule: SkillRule, skill: int
    ) -> tuple[Demand, _Path] | None:
        recipe = recipes[rule.recipe_id]
        demand = dict(used)
        extra = 0
        for row in recipe.reagents:
            before = demand.get(row.item_id, 0)
            after = before + row.quantity
            total = cost(row.item_id, after)
            if total is None:
                return None
            previous = cost(row.item_id, before)
            assert previous is not None  # Every retained prefix was fully priced.
            extra += total - previous
            if row.item_id in tracked:
                demand[row.item_id] = after
        end = min(skill + rule.skill_gain, catalogue.maximum_skill_level)
        step = RouteStep(recipe.recipe_id, recipe.recipe_name, skill, end, extra)
        # If no later rule needs an item, its stock no longer distinguishes paths.
        remaining = tuple(sorted((item, n) for item, n in demand.items() if last_use[item] >= end))
        return remaining, _Path(path.cost + extra, (*path.steps, step))

    # For identical skill and remaining market supply, only the best prefix matters.
    frontier: dict[int, dict[Demand, _Path]] = {start: {(): _Path()}}
    transitions = 0
    for skill in sorted(paths):
        for used, path in frontier.pop(skill, {}).items():
            for rule in paths[skill]:
                transitions += 1
                if transitions > MAX_TRANSITIONS:
                    return replace(result, status="search_limit_reached")
                candidate = advance(path, used, rule, skill)
                if candidate is None:
                    continue
                demand, extended = candidate
                destination = min(target, skill + rule.skill_gain)
                bucket = frontier.setdefault(destination, {})
                if demand not in bucket or extended.key() < bucket[demand].key():
                    bucket[demand] = extended

    if target not in frontier:
        return result
    best = frontier[target][()]
    counts = Counter(step.recipe_id for step in best.steps)
    shopping = aggregate_requirements(
        [(recipes[recipe_id], count) for recipe_id, count in counts.items()]
    ).price(snapshot)
    if shopping.total_cost_copper != best.cost:
        raise RuntimeError("Route cost does not match the combined shopping list.")
    return replace(result, status="optimal", steps=best.steps, shopping_list=shopping)
