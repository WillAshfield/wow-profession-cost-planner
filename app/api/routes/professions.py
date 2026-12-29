"""Thin, target-specific Midnight Alchemy profession routes."""

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field

from app.api.routes.auctions import PriceLevelUsedResponse, get_snapshot_cache
from app.domain.auctions import PurchaseAvailability
from app.domain.levelling import LevellingStatus, SkillGoal, assess_levelling
from app.domain.professions import ProfessionCatalogue, RecipeDetail
from app.domain.recipe_cost import RecipeAvailability
from app.domain.route_planner import MAX_RULES, RouteScenario, RouteStatus, SkillRule
from app.exceptions import (
    AmbiguousTargetProfessionError,
    AmbiguousTargetSkillTierError,
    BlizzardAuthenticationError,
    BlizzardError,
    BlizzardInvalidResponseError,
    BlizzardTimeoutError,
    BlizzardUpstreamError,
    InvalidProfessionDataError,
    InvalidSkillGoalError,
    ProfessionDataError,
    RecipeNotInCatalogueError,
    TargetProfessionNotFoundError,
    TargetSkillTierNotFoundError,
)
from app.services.auction_cache import AuctionSnapshotCache
from app.services.profession_data import ProfessionDataService
from app.services.recipe_cost import get_recipe_cost
from app.services.route_planner import get_levelling_route
from app.services.shopping_list import get_shopping_list

router = APIRouter(prefix="/api/professions/alchemy/midnight", tags=["professions"])


class CategoryMembershipResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    category_id: int | None = Field(default=None, gt=0)
    category_name: str


class RecipeSummaryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    recipe_id: int = Field(gt=0)
    recipe_name: str
    category_memberships: list[CategoryMembershipResponse]


class ProfessionCategoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    category_id: int | None = Field(default=None, gt=0)
    category_name: str
    recipes: list[RecipeSummaryResponse]


class ProfessionSummaryResponse(BaseModel):
    profession_id: int = Field(gt=0)
    profession_name: str
    skill_tier_id: int = Field(gt=0)
    skill_tier_name: str
    region: str
    category_count: int = Field(ge=0)
    recipe_count: int = Field(ge=0)
    fetched_at: datetime
    cache_ttl_seconds: int = Field(gt=0)


class LevellingResponse(BaseModel):
    profession_id: int = Field(gt=0)
    profession_name: str
    skill_tier_id: int = Field(gt=0)
    skill_tier_name: str
    region: str
    minimum_skill_level: int | None = Field(ge=0)
    maximum_skill_level: int | None = Field(ge=0)
    current_skill: int | None = Field(ge=0)
    target_skill: int | None = Field(ge=0)
    status: LevellingStatus
    skill_points_needed: int | None = Field(ge=0, description="Target minus current skill.")
    estimated_crafts: int | None = Field(
        ge=0, description="Zero at the target. Otherwise unknown without verified skill gains."
    )
    fetched_at: datetime


class ProfessionCatalogueResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    profession_id: int = Field(gt=0)
    profession_name: str
    skill_tier_id: int = Field(gt=0)
    skill_tier_name: str
    region: str
    categories: list[ProfessionCategoryResponse]
    recipe_count: int = Field(ge=0)
    fetched_at: datetime


class CraftedQuantityResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    value: int | None = Field(default=None, gt=0)
    minimum: int | None = Field(default=None, gt=0)
    maximum: int | None = Field(default=None, gt=0)


class RecipeReagentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    item_id: int = Field(gt=0)
    item_name: str
    quantity: int = Field(gt=0)


class RecipeDetailResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    recipe_id: int = Field(gt=0)
    recipe_name: str
    description: str | None
    reagents: list[RecipeReagentResponse]
    crafted_quantity: CraftedQuantityResponse | None
    region: str
    fetched_at: datetime


class PricedReagentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    item_id: int = Field(gt=0)
    item_name: str
    required_quantity: int = Field(gt=0)
    fulfilled_quantity: int = Field(ge=0)
    missing_quantity: int = Field(ge=0)
    availability: PurchaseAvailability
    known_subtotal_copper: int = Field(ge=0, description="Cost of the fulfilled quantity only.")
    formatted_known_subtotal: str
    price_levels_used: list[PriceLevelUsedResponse]


class ReagentCostResponse(PricedReagentResponse):
    quantity_per_craft: int = Field(gt=0)


class CostEstimateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    region: str
    availability: RecipeAvailability
    known_subtotal_copper: int = Field(ge=0, description="Sum of available supply costs.")
    formatted_known_subtotal: str
    total_cost_copper: int | None = Field(ge=0, description="Only available for full pricing.")
    formatted_total_cost: str | None
    auction_snapshot_fetched_at: datetime | None = Field(
        description="UTC snapshot time, or null when no reagents are reported."
    )


class RecipeCostResponse(CostEstimateResponse):
    recipe_id: int = Field(gt=0)
    recipe_name: str
    crafts: int = Field(gt=0)
    crafted_quantity: CraftedQuantityResponse | None
    reagents: list[ReagentCostResponse]
    recipe_fetched_at: datetime


class RecipeSelection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    recipe_id: int = Field(gt=0, description="Blizzard recipe ID from the catalogue")
    crafts: int = Field(default=1, gt=0, description="Number of crafting operations")


class ShoppingListRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recipes: list[RecipeSelection] = Field(min_length=1)


class ShoppingListRecipeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    recipe_id: int = Field(gt=0)
    recipe_name: str
    crafts: int = Field(gt=0)
    crafted_quantity: CraftedQuantityResponse | None
    has_reagents: bool = Field(description="Whether Blizzard reported reagents for this recipe.")
    recipe_fetched_at: datetime


class ReagentContributionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    recipe_id: int = Field(gt=0)
    quantity_per_craft: int = Field(gt=0)
    required_quantity: int = Field(gt=0)


class ShoppingListReagentResponse(PricedReagentResponse):
    contributions: list[ReagentContributionResponse]


class ShoppingListResponse(CostEstimateResponse):
    recipes: list[ShoppingListRecipeResponse]
    reagents: list[ShoppingListReagentResponse]


class SkillRuleInput(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", from_attributes=True)

    recipe_id: int = Field(gt=0)
    min_skill: int = Field(ge=0, description="Lowest starting skill for this rule, inclusive.")
    max_skill: int = Field(ge=0, description="Highest starting skill for this rule, inclusive.")
    skill_gain: int = Field(gt=0, description="Assumed fixed skill increase per craft.")


class RouteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)

    current_skill: int = Field(strict=True, ge=0)
    target_skill: int = Field(strict=True, ge=0)
    rules: list[SkillRuleInput] = Field(max_length=MAX_RULES)


class RouteStepResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    recipe_id: int = Field(gt=0)
    recipe_name: str
    skill_before: int = Field(ge=0)
    skill_after: int = Field(ge=0)
    cost_copper: int = Field(ge=0, description="Additional cost after earlier purchases.")


class RouteResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    conditional: Literal[True]
    rule_source: Literal["user_supplied"]
    scenario: RouteRequest
    status: RouteStatus
    region: str
    skill_tier_id: int
    catalogue_fetched_at: datetime
    auction_snapshot_fetched_at: datetime | None
    recipes_without_reagents: list[int]
    steps: list[RouteStepResponse]
    total_crafts: int | None = Field(ge=0)
    total_cost_copper: int | None = Field(ge=0)
    formatted_total_cost: str | None
    shopping_list: ShoppingListResponse | None


def get_profession_service(request: Request) -> ProfessionDataService:
    return request.app.state.profession_data_service


def _translate_error(
    error: Exception, *, data_name: str = "Blizzard profession data"
) -> HTTPException:
    if isinstance(error, BlizzardTimeoutError):
        return HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail=f"{data_name} timed out.",
        )
    if isinstance(error, RecipeNotInCatalogueError):
        return HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Recipe not found in the Midnight Alchemy catalogue.",
        )
    if isinstance(error, (TargetProfessionNotFoundError, TargetSkillTierNotFoundError)):
        return HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Midnight Alchemy profession data was not found.",
        )
    if isinstance(
        error,
        (
            BlizzardAuthenticationError,
            BlizzardInvalidResponseError,
            BlizzardUpstreamError,
            AmbiguousTargetProfessionError,
            AmbiguousTargetSkillTierError,
            InvalidProfessionDataError,
        ),
    ):
        return HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"{data_name} is unavailable.",
        )
    raise error


async def _catalogue(service: ProfessionDataService) -> ProfessionCatalogue:
    try:
        return await service.get_catalogue()
    except Exception as error:
        raise _translate_error(error) from None


async def _recipe(service: ProfessionDataService, recipe_id: int) -> RecipeDetail:
    try:
        return await service.get_recipe(recipe_id)
    except Exception as error:
        raise _translate_error(error) from None


@router.get(
    "",
    response_model=ProfessionSummaryResponse,
    summary="Summarize the Midnight Alchemy catalogue",
    description="Dynamically discovers Alchemy and Midnight Alchemy from Blizzard static data.",
)
async def midnight_alchemy_summary(
    service: Annotated[ProfessionDataService, Depends(get_profession_service)],
) -> ProfessionSummaryResponse:
    catalogue = await _catalogue(service)
    return ProfessionSummaryResponse(
        profession_id=catalogue.profession_id,
        profession_name=catalogue.profession_name,
        skill_tier_id=catalogue.skill_tier_id,
        skill_tier_name=catalogue.skill_tier_name,
        region=catalogue.region,
        category_count=len(catalogue.categories),
        recipe_count=catalogue.recipe_count,
        fetched_at=catalogue.fetched_at,
        cache_ttl_seconds=service.ttl_seconds,
    )


@router.get(
    "/levelling",
    response_model=LevellingResponse,
    summary="Check a Midnight Alchemy skill goal",
    description=(
        "Omit both levels to inspect the tier limits, or provide both to validate a goal. "
        "The reported skill gap does not establish the number of crafting operations."
    ),
)
async def midnight_alchemy_levelling(
    service: Annotated[ProfessionDataService, Depends(get_profession_service)],
    current_skill: Annotated[int | None, Query(ge=0)] = None,
    target_skill: Annotated[int | None, Query(ge=0)] = None,
) -> LevellingResponse:
    try:
        goal = SkillGoal(current_skill, target_skill)
        catalogue = await _catalogue(service)
        assessment = assess_levelling(catalogue, goal)
    except InvalidSkillGoalError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    return LevellingResponse(
        profession_id=catalogue.profession_id,
        profession_name=catalogue.profession_name,
        skill_tier_id=catalogue.skill_tier_id,
        skill_tier_name=catalogue.skill_tier_name,
        region=catalogue.region,
        minimum_skill_level=catalogue.minimum_skill_level,
        maximum_skill_level=catalogue.maximum_skill_level,
        current_skill=current_skill,
        target_skill=target_skill,
        status=assessment.status,
        skill_points_needed=assessment.skill_points_needed,
        estimated_crafts=assessment.estimated_crafts,
        fetched_at=catalogue.fetched_at,
    )


@router.get(
    "/recipes",
    response_model=ProfessionCatalogueResponse,
    summary="List Midnight Alchemy recipes",
    description="Returns skill-tier recipe references without fetching every recipe detail.",
)
async def midnight_alchemy_recipes(
    service: Annotated[ProfessionDataService, Depends(get_profession_service)],
) -> ProfessionCatalogueResponse:
    return ProfessionCatalogueResponse.model_validate(await _catalogue(service))


@router.get(
    "/recipes/{recipe_id}",
    response_model=RecipeDetailResponse,
    summary="Get one Midnight Alchemy recipe",
    description="Validates membership in the catalogue before requesting Blizzard recipe detail.",
)
async def midnight_alchemy_recipe(
    recipe_id: Annotated[int, Path(gt=0, description="Blizzard recipe ID from the catalogue")],
    service: Annotated[ProfessionDataService, Depends(get_profession_service)],
) -> RecipeDetailResponse:
    return RecipeDetailResponse.model_validate(await _recipe(service, recipe_id))


@router.get(
    "/recipes/{recipe_id}/cost",
    response_model=RecipeCostResponse,
    summary="Estimate reagent costs for a Midnight Alchemy recipe",
    description=(
        "Prices the required reagents against one regional commodity snapshot, cheapest first. "
        "Only full availability produces a total. The subtotal covers available units only. "
        "Recipes without reported reagents return no_reagents and skip the snapshot."
    ),
)
async def midnight_alchemy_recipe_cost(
    recipe_id: Annotated[int, Path(gt=0, description="Blizzard recipe ID from the catalogue")],
    service: Annotated[ProfessionDataService, Depends(get_profession_service)],
    cache: Annotated[AuctionSnapshotCache, Depends(get_snapshot_cache)],
    crafts: Annotated[int, Query(gt=0, description="Number of crafting operations")] = 1,
) -> RecipeCostResponse:
    try:
        cost = await get_recipe_cost(
            recipe_id=recipe_id,
            crafts=crafts,
            profession_service=service,
            snapshot_cache=cache,
        )
    except (BlizzardError, ProfessionDataError) as error:
        raise _translate_error(error, data_name="Blizzard data") from None
    return RecipeCostResponse.model_validate(cost)


@router.post(
    "/shopping-list",
    response_model=ShoppingListResponse,
    summary="Price a combined Midnight Alchemy shopping list",
    description=(
        "Combines repeated recipe IDs, then prices each shared reagent once against a single "
        "commodity snapshot. A complete total requires every recipe to report reagents and "
        "every required unit to be available. The list is calculated without saving it."
    ),
)
async def midnight_alchemy_shopping_list(
    selection: ShoppingListRequest,
    service: Annotated[ProfessionDataService, Depends(get_profession_service)],
    cache: Annotated[AuctionSnapshotCache, Depends(get_snapshot_cache)],
) -> ShoppingListResponse:
    try:
        result = await get_shopping_list(
            recipes=((row.recipe_id, row.crafts) for row in selection.recipes),
            profession_service=service,
            snapshot_cache=cache,
        )
    except (BlizzardError, ProfessionDataError) as error:
        raise _translate_error(error, data_name="Blizzard data") from None
    return ShoppingListResponse.model_validate(result)


@router.post(
    "/levelling/route",
    response_model=RouteResponse,
    summary="Find a cheapest fully purchasable route under user-supplied rules",
    description=(
        "Every result is conditional on the supplied fixed skill gains and eligibility ranges. "
        "Blizzard does not verify these assumptions. All steps share one commodity snapshot."
    ),
)
async def midnight_alchemy_route(
    request: RouteRequest,
    service: Annotated[ProfessionDataService, Depends(get_profession_service)],
    cache: Annotated[AuctionSnapshotCache, Depends(get_snapshot_cache)],
) -> RouteResponse:
    try:
        scenario = RouteScenario(
            current_skill=request.current_skill,
            target_skill=request.target_skill,
            rules=tuple(SkillRule(**rule.model_dump()) for rule in request.rules),
        )
        result = await get_levelling_route(
            scenario=scenario, profession_service=service, snapshot_cache=cache
        )
    except InvalidSkillGoalError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    except (BlizzardError, ProfessionDataError) as error:
        raise _translate_error(error, data_name="Blizzard data") from None
    return RouteResponse.model_validate(result)
