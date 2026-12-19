-- +goose Up
ALTER TABLE subscription_plans
ADD COLUMN tagline jsonb NOT NULL DEFAULT '{}'::jsonb,
ADD COLUMN highlights jsonb NOT NULL DEFAULT '{}'::jsonb,
ADD COLUMN perks jsonb NOT NULL DEFAULT '{}'::jsonb,
ADD COLUMN badge varchar(32),
ADD COLUMN image_url text;

ALTER TABLE subscription_plans
ADD CONSTRAINT subscription_plans_tagline_is_object CHECK (jsonb_typeof(tagline) = 'object'),
ADD CONSTRAINT subscription_plans_tagline_has_supported_keys CHECK (
    tagline - 'HY-AM' - 'EN-US' - 'RU-RU' = '{}'::jsonb
),
ADD CONSTRAINT subscription_plans_tagline_hy_am_value_is_string CHECK (
    NOT tagline ? 'HY-AM'
    OR (
        jsonb_typeof(tagline -> 'HY-AM') = 'string'
        AND btrim(tagline ->> 'HY-AM') <> ''
    )
),
ADD CONSTRAINT subscription_plans_tagline_en_us_value_is_string CHECK (
    NOT tagline ? 'EN-US'
    OR (
        jsonb_typeof(tagline -> 'EN-US') = 'string'
        AND btrim(tagline ->> 'EN-US') <> ''
    )
),
ADD CONSTRAINT subscription_plans_tagline_ru_ru_value_is_string CHECK (
    NOT tagline ? 'RU-RU'
    OR (
        jsonb_typeof(tagline -> 'RU-RU') = 'string'
        AND btrim(tagline ->> 'RU-RU') <> ''
    )
),
ADD CONSTRAINT subscription_plans_highlights_values_not_blank CHECK (
    localized_text_array_values_not_blank(highlights)
),
ADD CONSTRAINT subscription_plans_perks_values_not_blank CHECK (
    localized_text_array_values_not_blank(perks)
),
ADD CONSTRAINT subscription_plans_badge_valid CHECK (
    badge IS NULL OR badge IN ('new', 'best_value')
),
ADD CONSTRAINT subscription_plans_image_url_not_blank CHECK (
    image_url IS NULL OR btrim(image_url) <> ''
),
ADD CONSTRAINT subscription_plans_image_url_max_length CHECK (
    image_url IS NULL OR char_length(image_url) <= 2048
);

-- +goose Down
ALTER TABLE subscription_plans
DROP CONSTRAINT IF EXISTS subscription_plans_image_url_max_length,
DROP CONSTRAINT IF EXISTS subscription_plans_image_url_not_blank,
DROP CONSTRAINT IF EXISTS subscription_plans_badge_valid,
DROP CONSTRAINT IF EXISTS subscription_plans_perks_values_not_blank,
DROP CONSTRAINT IF EXISTS subscription_plans_highlights_values_not_blank,
DROP CONSTRAINT IF EXISTS subscription_plans_tagline_ru_ru_value_is_string,
DROP CONSTRAINT IF EXISTS subscription_plans_tagline_en_us_value_is_string,
DROP CONSTRAINT IF EXISTS subscription_plans_tagline_hy_am_value_is_string,
DROP CONSTRAINT IF EXISTS subscription_plans_tagline_has_supported_keys,
DROP CONSTRAINT IF EXISTS subscription_plans_tagline_is_object;

ALTER TABLE subscription_plans
DROP COLUMN IF EXISTS image_url,
DROP COLUMN IF EXISTS badge,
DROP COLUMN IF EXISTS perks,
DROP COLUMN IF EXISTS highlights,
DROP COLUMN IF EXISTS tagline;
