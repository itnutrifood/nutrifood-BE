-- +goose Up
ALTER TABLE users
ADD COLUMN avatar_url text;

ALTER TABLE users
ADD CONSTRAINT users_avatar_url_valid CHECK (
    btrim(avatar_url) <> ''
    AND char_length(avatar_url) <= 2048
);

-- +goose Down
ALTER TABLE users
DROP CONSTRAINT IF EXISTS users_avatar_url_valid;

ALTER TABLE users
DROP COLUMN IF EXISTS avatar_url;
