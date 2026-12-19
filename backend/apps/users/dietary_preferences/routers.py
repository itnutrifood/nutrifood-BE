from fastapi import APIRouter

from backend.apps.accounts.dependencies import RequireAuth
from backend.apps.users.dietary_preferences.schemas import DietaryPreferences
from backend.apps.users.dietary_preferences.service import (
    get_dietary_preferences,
    replace_dietary_preferences,
)
from backend.config.database import DbPool

router = APIRouter(prefix="/dietary-preferences", tags=["dietary-preferences"])


@router.get("", response_model=DietaryPreferences)
async def read_dietary_preferences(
    current_user: RequireAuth,
    pool: DbPool,
) -> DietaryPreferences:
    return await get_dietary_preferences(pool, current_user.id)


@router.put("", response_model=DietaryPreferences)
async def set_dietary_preferences(
    preferences: DietaryPreferences,
    current_user: RequireAuth,
    pool: DbPool,
) -> DietaryPreferences:
    return await replace_dietary_preferences(pool, current_user.id, preferences)
