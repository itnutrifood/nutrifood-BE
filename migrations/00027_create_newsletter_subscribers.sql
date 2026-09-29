-- +goose Up
CREATE TABLE newsletter_subscribers (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email varchar(320) NOT NULL UNIQUE,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT newsletter_subscribers_email_not_blank CHECK (btrim(email) <> ''),
    CONSTRAINT newsletter_subscribers_email_lowercase CHECK (email = lower(email))
);

CREATE INDEX newsletter_subscribers_created_at_idx
ON newsletter_subscribers(created_at DESC, id DESC);

-- +goose Down
DROP TABLE IF EXISTS newsletter_subscribers;
