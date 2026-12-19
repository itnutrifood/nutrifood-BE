from collections.abc import Mapping
from typing import cast
from uuid import UUID

import asyncpg

from backend.apps.users.dietary_preferences.enums import DietType
from backend.apps.users.dietary_preferences.schemas import DietaryPreferences

DIETARY_PREFERENCE_COLUMNS = """
    diet_type,
    daily_calorie_goal,
    meals_per_day,
    prefer_organic,
    gluten_free_only,
    meal_prep_friendly
"""


def dietary_preferences_from_record(record: Mapping[str, object]) -> DietaryPreferences:
    diet_type = cast(str | None, record["diet_type"])
    return DietaryPreferences(
        diet_type=DietType(diet_type) if diet_type is not None else None,
        daily_calorie_goal=cast(int | None, record["daily_calorie_goal"]),
        meals_per_day=cast(int | None, record["meals_per_day"]),
        prefer_organic=cast(bool, record["prefer_organic"]),
        gluten_free_only=cast(bool, record["gluten_free_only"]),
        meal_prep_friendly=cast(bool, record["meal_prep_friendly"]),
    )


async def get_dietary_preferences(
    pool: asyncpg.Pool,
    user_id: UUID,
) -> DietaryPreferences | None:
    record = cast(
        Mapping[str, object] | None,
        await pool.fetchrow(
            f"""
            SELECT {DIETARY_PREFERENCE_COLUMNS}
            FROM user_dietary_preferences
            WHERE user_id = $1
            """,
            user_id,
        ),
    )
    return dietary_preferences_from_record(record) if record is not None else None


async def upsert_dietary_preferences(
    pool: asyncpg.Pool,
    user_id: UUID,
    preferences: DietaryPreferences,
) -> DietaryPreferences:
    record = cast(
        Mapping[str, object] | None,
        await pool.fetchrow(
            f"""
            INSERT INTO user_dietary_preferences (
                user_id,
                diet_type,
                daily_calorie_goal,
                meals_per_day,
                prefer_organic,
                gluten_free_only,
                meal_prep_friendly
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7)
            ON CONFLICT (user_id) DO UPDATE
            SET diet_type = EXCLUDED.diet_type,
                daily_calorie_goal = EXCLUDED.daily_calorie_goal,
                meals_per_day = EXCLUDED.meals_per_day,
                prefer_organic = EXCLUDED.prefer_organic,
                gluten_free_only = EXCLUDED.gluten_free_only,
                meal_prep_friendly = EXCLUDED.meal_prep_friendly
            RETURNING {DIETARY_PREFERENCE_COLUMNS}
            """,
            user_id,
            preferences.diet_type.value if preferences.diet_type is not None else None,
            preferences.daily_calorie_goal,
            preferences.meals_per_day,
            preferences.prefer_organic,
            preferences.gluten_free_only,
            preferences.meal_prep_friendly,
        ),
    )
    if record is None:
        raise RuntimeError("Dietary preferences upsert did not return a row")
    return dietary_preferences_from_record(record)
