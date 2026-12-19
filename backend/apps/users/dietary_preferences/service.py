from uuid import UUID

import asyncpg

from backend.apps.users.dietary_preferences import repository
from backend.apps.users.dietary_preferences.schemas import (
    DEFAULT_DIETARY_PREFERENCES,
    DietaryPreferences,
)


async def get_dietary_preferences(
    pool: asyncpg.Pool,
    user_id: UUID,
) -> DietaryPreferences:
    preferences = await repository.get_dietary_preferences(pool, user_id)
    if preferences is None:
        return DEFAULT_DIETARY_PREFERENCES.model_copy()
    return preferences


async def replace_dietary_preferences(
    pool: asyncpg.Pool,
    user_id: UUID,
    preferences: DietaryPreferences,
) -> DietaryPreferences:
    return await repository.upsert_dietary_preferences(pool, user_id, preferences)
