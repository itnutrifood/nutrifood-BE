-- +goose Up
ALTER TABLE users
ADD COLUMN phone varchar(16),
ADD COLUMN birth_date date,
ADD COLUMN gender varchar(32),
ADD COLUMN fitness_goal varchar(32);

ALTER TABLE users
ADD CONSTRAINT users_phone_e164 CHECK (
    phone ~ '^\+[1-9][0-9]{7,14}$'
),
ADD CONSTRAINT users_birth_date_min CHECK (birth_date >= DATE '1900-01-01'),
ADD CONSTRAINT users_gender_valid CHECK (
    gender IN ('male', 'female', 'other', 'prefer_not_to_say')
),
ADD CONSTRAINT users_fitness_goal_valid CHECK (
    fitness_goal IN (
        'lose_weight',
        'maintain_weight',
        'build_muscle',
        'eat_healthier',
        'improve_energy'
    )
);

-- +goose Down
ALTER TABLE users
DROP CONSTRAINT IF EXISTS users_fitness_goal_valid,
DROP CONSTRAINT IF EXISTS users_gender_valid,
DROP CONSTRAINT IF EXISTS users_birth_date_min,
DROP CONSTRAINT IF EXISTS users_phone_e164;

ALTER TABLE users
DROP COLUMN IF EXISTS fitness_goal,
DROP COLUMN IF EXISTS gender,
DROP COLUMN IF EXISTS birth_date,
DROP COLUMN IF EXISTS phone;
