"""Fetch just the recipe details and market data needed by a conditional route."""

import asyncio

from app.domain.route_planner import (
    RouteResult,
    RouteScenario,
    optimise_route,
    skill_paths,
    validate_scenario,
)
from app.domain.shopping_list import aggregate_requirements
from app.services.auction_cache import AuctionSnapshotCache
from app.services.profession_data import ProfessionDataService


async def get_levelling_route(
    *,
    scenario: RouteScenario,
    profession_service: ProfessionDataService,
    snapshot_cache: AuctionSnapshotCache,
) -> RouteResult:
    catalogue = await profession_service.get_catalogue()
    terminal = validate_scenario(scenario, catalogue)
    if terminal is not None:
        return terminal

    paths = skill_paths(scenario)
    if not paths:
        return RouteResult(
            scenario,
            catalogue.region,
            catalogue.skill_tier_id,
            catalogue.fetched_at,
            "no_skill_path",
        )
    ids = {rule.recipe_id for choices in paths.values() for rule in choices}
    recipes = {rid: await profession_service.get_recipe(rid) for rid in sorted(ids)}
    excluded = tuple(rid for rid, recipe in recipes.items() if not recipe.reagents)
    if excluded:
        paths = skill_paths(scenario, exclude=excluded)
        if not paths:
            return RouteResult(
                scenario,
                catalogue.region,
                catalogue.skill_tier_id,
                catalogue.fetched_at,
                "missing_reagents",
                recipes_without_reagents=excluded,
            )

    # Check for inconsistent reagent identities before any commodity download.
    aggregate_requirements([(recipe, 1) for recipe in recipes.values()])
    snapshot = await snapshot_cache.get_snapshot()
    return await asyncio.to_thread(
        optimise_route,
        scenario=scenario,
        catalogue=catalogue,
        paths=paths,
        recipes=recipes,
        snapshot=snapshot,
        excluded=excluded,
    )
