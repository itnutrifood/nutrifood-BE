-- +goose Up
-- A plan's daily schedule is an array of at most 10 entries, ordered by strictly ascending time:
-- [{"time": "08:00", "label": {"HY-AM": ..., "EN-US": ..., "RU-RU": ...},
--   "meal_name": {"EN-US": ...}, "calories_kcal": 420}]
-- "label" needs every supported language; "meal_name" (any non-empty subset of the supported
-- languages) and "calories_kcal" (an integer from 0 to 5000) are optional and omitted when unset.
-- +goose StatementBegin
CREATE FUNCTION subscription_plan_daily_schedule_is_valid(schedule jsonb)
RETURNS boolean AS $$
    SELECT CASE
        WHEN schedule IS NULL OR jsonb_typeof(schedule) <> 'array' THEN false
        WHEN jsonb_array_length(schedule) > 10 THEN false
        ELSE NOT EXISTS (
            SELECT 1
            FROM jsonb_array_elements(schedule) AS entry(item)
            WHERE CASE
                WHEN jsonb_typeof(item) <> 'object' THEN true
                WHEN item - 'time' - 'label' - 'meal_name' - 'calories_kcal' <> '{}'::jsonb
                    THEN true
                WHEN NOT item ? 'time' OR jsonb_typeof(item -> 'time') <> 'string' THEN true
                WHEN NOT (item ->> 'time') ~ '^([01][0-9]|2[0-3]):[0-5][0-9]$' THEN true
                WHEN NOT item ? 'label' OR jsonb_typeof(item -> 'label') <> 'object' THEN true
                WHEN NOT (item -> 'label') ?& ARRAY['HY-AM', 'EN-US', 'RU-RU'] THEN true
                WHEN EXISTS (
                    SELECT 1
                    FROM jsonb_each(item -> 'label') AS label_value(language, value)
                    WHERE language NOT IN ('HY-AM', 'EN-US', 'RU-RU')
                        OR jsonb_typeof(value) <> 'string'
                        OR btrim(value #>> '{}') = ''
                        OR char_length(value #>> '{}') > 255
                ) THEN true
                WHEN item ? 'meal_name' AND jsonb_typeof(item -> 'meal_name') <> 'object' THEN true
                WHEN item ? 'meal_name' AND item -> 'meal_name' = '{}'::jsonb THEN true
                WHEN item ? 'meal_name' AND EXISTS (
                    SELECT 1
                    FROM jsonb_each(item -> 'meal_name') AS meal_name_value(language, value)
                    WHERE language NOT IN ('HY-AM', 'EN-US', 'RU-RU')
                        OR jsonb_typeof(value) <> 'string'
                        OR btrim(value #>> '{}') = ''
                        OR char_length(value #>> '{}') > 255
                ) THEN true
                WHEN item ? 'calories_kcal'
                    AND jsonb_typeof(item -> 'calories_kcal') <> 'number' THEN true
                WHEN item ? 'calories_kcal'
                    AND NOT (item ->> 'calories_kcal') ~ '^[0-9]{1,4}$' THEN true
                WHEN item ? 'calories_kcal'
                    AND (item ->> 'calories_kcal')::integer > 5000 THEN true
                ELSE false
            END
        )
        AND NOT EXISTS (
            SELECT 1
            FROM jsonb_array_elements(schedule) WITH ORDINALITY AS current_entry(item, ordinal)
            INNER JOIN jsonb_array_elements(schedule) WITH ORDINALITY AS next_entry(item, ordinal)
                ON next_entry.ordinal = current_entry.ordinal + 1
            WHERE (current_entry.item ->> 'time') COLLATE "C"
                >= (next_entry.item ->> 'time') COLLATE "C"
        )
    END;
$$ LANGUAGE sql IMMUTABLE;
-- +goose StatementEnd

ALTER TABLE subscription_plans
ADD COLUMN daily_schedule jsonb NOT NULL DEFAULT '[]'::jsonb;

ALTER TABLE subscription_plans
ADD CONSTRAINT subscription_plans_daily_schedule_is_short_array CHECK (
    CASE
        WHEN jsonb_typeof(daily_schedule) = 'array' THEN jsonb_array_length(daily_schedule) <= 10
        ELSE false
    END
),
ADD CONSTRAINT subscription_plans_daily_schedule_is_valid CHECK (
    subscription_plan_daily_schedule_is_valid(daily_schedule)
);

-- +goose Down
ALTER TABLE subscription_plans
DROP CONSTRAINT IF EXISTS subscription_plans_daily_schedule_is_valid,
DROP CONSTRAINT IF EXISTS subscription_plans_daily_schedule_is_short_array;

ALTER TABLE subscription_plans
DROP COLUMN IF EXISTS daily_schedule;

DROP FUNCTION IF EXISTS subscription_plan_daily_schedule_is_valid(jsonb);
