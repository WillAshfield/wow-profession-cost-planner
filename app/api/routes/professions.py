"""Thin, target-specific Midnight Alchemy profession routes."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Request, status
from pydantic import BaseModel, ConfigDict, Field

from app.domain.professions import ProfessionCatalogue, RecipeDetail
from app.exceptions import (
    AmbiguousTargetProfessionError,
    AmbiguousTargetSkillTierError,
    BlizzardAuthenticationError,
    BlizzardInvalidResponseError,
    BlizzardTimeoutError,
    BlizzardUpstreamError,
    InvalidProfessionDataError,
    RecipeNotInCatalogueError,
    TargetProfessionNotFoundError,
    TargetSkillTierNotFoundError,
)
from app.services.profession_data import ProfessionDataService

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


def get_profession_service(request: Request) -> ProfessionDataService:
    return request.app.state.profession_data_service


def _translate_error(error: Exception) -> HTTPException:
    if isinstance(error, BlizzardTimeoutError):
        return HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Blizzard profession data timed out.",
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
            detail="Blizzard profession data is unavailable.",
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
