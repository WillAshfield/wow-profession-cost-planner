"""Compare conditional optimisation against exhaustive synthetic routes and per-unit prices."""

from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime
from random import Random

import pytest

from app.domain import route_planner
from app.domain.auctions import normalize_commodity_auctions
from app.domain.professions import (
    CraftedQuantity,
    ProfessionCatalogue,
    RecipeDetail,
    RecipeReagent,
)
from app.domain.route_planner import (
    RouteResult,
    RouteScenario,
    SkillRule,
    optimise_route,
    skill_paths,
)
from app.exceptions import InvalidSkillGoalError

NOW = datetime(2026, 7, 16, 12, tzinfo=UTC)
CATALOGUE = ProfessionCatalogue(1, "Alchemy", 2, "Midnight Alchemy", "eu", (), NOW, 1, 100)


def recipe(recipe_id: int, *items: tuple[int, int]) -> RecipeDetail:
    return RecipeDetail(
        recipe_id=recipe_id,
        recipe_name=f"Recipe {recipe_id}",
        description=None,
        reagents=tuple(RecipeReagent(item, f"Herb {item}", n) for item, n in items),
        crafted_quantity=CraftedQuantity(value=9),
        region="eu",
        fetched_at=NOW,
    )


def solve(
    scenario: RouteScenario,
    details: list[RecipeDetail],
    supply: dict[int, list[int]],
) -> RouteResult:
    market = normalize_commodity_auctions(
        [
            {"item": {"id": item}, "quantity": 1, "unit_price": price}
            for item, units in supply.items()
            for price in units
        ],
        region="eu",
        fetched_at=NOW,
    )
    return optimise_route(
        scenario=scenario,
        catalogue=CATALOGUE,
        paths=skill_paths(scenario),
        recipes={row.recipe_id: row for row in details},
        snapshot=market,
        excluded=(),
    )


@pytest.mark.parametrize("first_stock", [[1], [100, 1]])
def test_keep_more_expensive_prefix_that_saves_supply_for_later(first_stock: list[int]) -> None:
    # Starting with recipe 10 spends the only cheap unit also needed by recipe 12.
    details = [recipe(10, (1, 1)), recipe(11, (2, 1)), recipe(12, (1, 1))]
    scenario = RouteScenario(
        1, 3, (SkillRule(10, 1, 1, 1), SkillRule(11, 1, 1, 1), SkillRule(12, 2, 2, 1))
    )
    plan = solve(scenario, details, {1: first_stock, 2: [3]})
    assert plan.status == "optimal"
    assert [(s.recipe_id, s.cost_copper) for s in plan.steps] == [(11, 3), (12, 1)]
    assert plan.total_cost_copper == 4


def test_price_levels_and_piecewise_gains_follow_pre_craft_skill() -> None:
    scenario = RouteScenario(94, 99, (SkillRule(10, 96, 100, 4), SkillRule(10, 94, 95, 1)))
    plan = solve(scenario, [recipe(10, (1, 2))], {1: [200, 100, 200, 100, 100, 200]})
    assert [(s.skill_before, s.skill_after, s.cost_copper) for s in plan.steps] == [
        (94, 95, 200),
        (95, 96, 300),
        (96, 100, 400),
    ]
    assert plan.total_crafts == 3
    assert plan.total_cost_copper == 900
    assert plan.formatted_total_cost == "9s 0c"
    assert plan.shopping_list is not None
    assert plan.shopping_list.recipes[0].crafts == 3
    assert plan.shopping_list.reagents[0].required_quantity == 6


def test_cheapest_route_can_require_more_crafts_and_exact_large_integers() -> None:
    large = 10**24
    scenario = RouteScenario(1, 3, (SkillRule(10, 1, 2, 2), SkillRule(11, 1, 2, 1)))
    result = solve(
        scenario, [recipe(10, (1, 1)), recipe(11, (2, 1))], {1: [2 * large + 1], 2: [large, large]}
    )
    assert result.total_cost_copper == 2 * large
    assert [step.recipe_id for step in result.steps] == [11, 11]


def test_zero_cost_ties_use_fewer_crafts_then_recipe_ids_regardless_of_input_order() -> None:
    rules = (SkillRule(10, 1, 2, 1), SkillRule(12, 1, 2, 2), SkillRule(11, 1, 2, 2))
    for order in (rules, rules[::-1]):
        plan = solve(
            RouteScenario(1, 3, order), [recipe(i, (1, 1)) for i in (10, 11, 12)], {1: [0, 0]}
        )
        assert plan.total_cost_copper == 0
        assert plan.formatted_total_cost == "0c"
        assert [step.recipe_id for step in plan.steps] == [11]


def test_limit_never_returns_an_unproven_winner(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(route_planner, "MAX_TRANSITIONS", 1)
    scenario = RouteScenario(1, 2, (SkillRule(10, 1, 1, 1), SkillRule(11, 1, 1, 1)))
    result = solve(scenario, [recipe(10, (1, 1)), recipe(11, (2, 1))], {1: [10], 2: [1]})
    assert result.status == "search_limit_reached"
    assert result.steps == ()
    assert result.total_cost_copper is result.total_crafts is result.shopping_list is None


@pytest.mark.parametrize(
    "args", [(0, 1, 2, 1), (1, 0, 1, 0), (1, 3, 1, 1), (1, 1, 2, True), (1, -1, 2, 1)]
)
def test_reject_invalid_skill_rules(args: tuple[int, int, int, int]) -> None:
    with pytest.raises(InvalidSkillGoalError):
        SkillRule(*args)


def test_no_assumed_progress_through_gap() -> None:
    scenario = RouteScenario(1, 5, (SkillRule(10, 1, 1, 1), SkillRule(10, 3, 4, 1)))
    assert skill_paths(scenario) == {}
    jumping = replace(scenario, rules=(*scenario.rules, SkillRule(11, 1, 1, 2)))
    assert skill_paths(jumping)[1] == (SkillRule(11, 1, 1, 2),)


def exhaustive(
    scenario: RouteScenario, details: list[RecipeDetail], supply: dict[int, list[int]]
) -> tuple[int, int, tuple[int, ...]] | None:
    """Enumerate every sequence, then independently buy individual units at the end."""
    recipes = {r.recipe_id: r for r in details}
    pending = [(scenario.current_skill, ())]
    winners = []
    while pending:
        skill, sequence = pending.pop()
        if skill < scenario.target_skill:
            for rule in scenario.rules:
                if rule.min_skill <= skill <= rule.max_skill:
                    pending.append((skill + rule.skill_gain, (*sequence, rule.recipe_id)))
            continue
        demand: Counter[int] = Counter()
        for rid in sequence:
            for row in recipes[rid].reagents:
                demand[row.item_id] += row.quantity
        if all(len(supply[item]) >= qty for item, qty in demand.items()):
            total = sum(sum(sorted(supply[item])[:qty]) for item, qty in demand.items())
            winners.append((total, len(sequence), sequence))
    return min(winners, default=None)


def test_search_matches_exhaustive_pricing_on_small_markets() -> None:
    rng = Random(707)
    for _ in range(150):
        supply = {i: [rng.randrange(10) for _ in range(rng.randrange(12))] for i in range(1, 4)}
        details = []
        rules = []
        for rid in (10, 11, 12):
            items = rng.sample([1, 2, 3], rng.randint(1, 2))
            details.append(recipe(rid, *((i, rng.randint(1, 2)) for i in items)))
            rules.append(
                SkillRule(rid, 1 if rid == 10 else rng.randint(1, 4), 6, rng.randint(1, 3))
            )
        scenario = RouteScenario(1, rng.randint(2, 7), tuple(rules))
        expected = exhaustive(scenario, details, supply)
        actual = solve(scenario, details, supply)
        if expected is None:
            assert actual.status == "insufficient_supply"
            assert actual.total_cost_copper is None
        else:
            assert actual.status == "optimal"
            assert (
                actual.total_cost_copper,
                actual.total_crafts,
                tuple(s.recipe_id for s in actual.steps),
            ) == expected
            assert sum(s.cost_copper for s in actual.steps) == expected[0]


def test_past_materials_do_not_multiply_future_search_states() -> None:
    # 2**20 possible sequences. The two stocks at one skill never matter at the next.
    rules = tuple(SkillRule(i, i // 2, i // 2, 1) for i in range(2, 42))
    result = solve(
        RouteScenario(1, 21, rules),
        [recipe(i, (i, 1)) for i in range(2, 42)],
        {i: [i] for i in range(2, 42)},
    )
    assert result.status == "optimal"
    assert [s.recipe_id for s in result.steps] == list(range(2, 42, 2))
    assert result.total_cost_copper == sum(range(2, 42, 2))


def test_nonconsecutive_uses_of_the_same_item_share_its_stock() -> None:
    scenario = RouteScenario(
        1,
        4,
        (
            SkillRule(10, 1, 1, 1),
            SkillRule(11, 2, 2, 1),
            SkillRule(12, 3, 3, 1),
        ),
    )
    details = [recipe(10, (1, 1)), recipe(11, (2, 1)), recipe(12, (1, 1))]
    result = solve(scenario, details, {1: [10, 90], 2: [20]})
    assert [step.cost_copper for step in result.steps] == [10, 20, 90]
    assert result.total_cost_copper == 120
