from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from backend.apps.users.dietary_preferences.enums import DietType

MIN_DAILY_CALORIE_GOAL = 800
MAX_DAILY_CALORIE_GOAL = 3500
MIN_MEALS_PER_DAY = 2
MAX_MEALS_PER_DAY = 6

DailyCalorieGoal = Annotated[
    int,
    Field(ge=MIN_DAILY_CALORIE_GOAL, le=MAX_DAILY_CALORIE_GOAL),
]
MealsPerDay = Annotated[int, Field(ge=MIN_MEALS_PER_DAY, le=MAX_MEALS_PER_DAY)]


class DietaryPreferences(BaseModel):
    """Full set of dietary preferences; PUT replaces every field."""

    model_config = ConfigDict(extra="forbid")

    diet_type: DietType | None
    daily_calorie_goal: DailyCalorieGoal | None
    meals_per_day: MealsPerDay | None
    prefer_organic: bool
    gluten_free_only: bool
    meal_prep_friendly: bool


DEFAULT_DIETARY_PREFERENCES = DietaryPreferences(
    diet_type=None,
    daily_calorie_goal=None,
    meals_per_day=None,
    prefer_organic=False,
    gluten_free_only=False,
    meal_prep_friendly=False,
)
