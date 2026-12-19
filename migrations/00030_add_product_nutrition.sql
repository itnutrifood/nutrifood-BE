-- +goose Up
ALTER TABLE products
ADD COLUMN calories_kcal integer
    CONSTRAINT products_calories_kcal_range CHECK (
        calories_kcal IS NULL OR calories_kcal BETWEEN 0 AND 10000
    ),
ADD COLUMN protein_g numeric(6, 1)
    CONSTRAINT products_protein_g_non_negative CHECK (protein_g IS NULL OR protein_g >= 0),
ADD COLUMN carbs_g numeric(6, 1)
    CONSTRAINT products_carbs_g_non_negative CHECK (carbs_g IS NULL OR carbs_g >= 0),
ADD COLUMN fat_g numeric(6, 1)
    CONSTRAINT products_fat_g_non_negative CHECK (fat_g IS NULL OR fat_g >= 0);

-- +goose Down
ALTER TABLE products
DROP COLUMN IF EXISTS fat_g,
DROP COLUMN IF EXISTS carbs_g,
DROP COLUMN IF EXISTS protein_g,
DROP COLUMN IF EXISTS calories_kcal;
