-- +goose Up
CREATE TABLE user_dietary_preferences (
    user_id uuid PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    diet_type varchar(32),
    daily_calorie_goal integer,
    meals_per_day smallint,
    prefer_organic boolean NOT NULL DEFAULT false,
    gluten_free_only boolean NOT NULL DEFAULT false,
    meal_prep_friendly boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT user_dietary_preferences_diet_type_valid CHECK (
        diet_type IN (
            'balanced',
            'keto',
            'paleo',
            'vegetarian',
            'vegan',
            'mediterranean',
            'low_carb',
            'high_protein'
        )
    ),
    CONSTRAINT user_dietary_preferences_daily_calorie_goal_range CHECK (
        daily_calorie_goal BETWEEN 800 AND 3500
    ),
    CONSTRAINT user_dietary_preferences_meals_per_day_range CHECK (
        meals_per_day BETWEEN 2 AND 6
    )
);

CREATE TRIGGER user_dietary_preferences_set_updated_at
BEFORE UPDATE ON user_dietary_preferences
FOR EACH ROW
EXECUTE FUNCTION set_updated_at();

-- +goose Down
DROP TRIGGER IF EXISTS user_dietary_preferences_set_updated_at
ON user_dietary_preferences;
DROP TABLE IF EXISTS user_dietary_preferences;
