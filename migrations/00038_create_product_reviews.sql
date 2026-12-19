-- +goose Up
CREATE TABLE product_reviews (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    product_id uuid NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    rating smallint NOT NULL,
    comment text,
    status varchar(16) NOT NULL DEFAULT 'published',
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT product_reviews_rating_valid CHECK (rating BETWEEN 1 AND 5),
    CONSTRAINT product_reviews_comment_valid CHECK (
        comment IS NULL OR (btrim(comment) <> '' AND char_length(comment) <= 2000)
    ),
    CONSTRAINT product_reviews_status_valid CHECK (status IN ('published', 'hidden')),
    CONSTRAINT product_reviews_product_user_key UNIQUE (product_id, user_id)
);

-- Public listing: a product's published reviews, newest first.
CREATE INDEX product_reviews_public_order_idx
ON product_reviews(product_id, status, created_at DESC, id DESC);

-- Rating average and review count per product (index-only scans for the aggregates).
CREATE INDEX product_reviews_published_rating_idx
ON product_reviews(product_id, rating)
WHERE status = 'published';

-- Admin moderation list, newest first.
CREATE INDEX product_reviews_admin_created_idx
ON product_reviews(created_at DESC, id DESC);

-- Cascading deletes from users.
CREATE INDEX product_reviews_user_idx
ON product_reviews(user_id);

CREATE TRIGGER product_reviews_set_updated_at
BEFORE UPDATE ON product_reviews
FOR EACH ROW
EXECUTE FUNCTION set_updated_at();

-- +goose Down
DROP TRIGGER IF EXISTS product_reviews_set_updated_at ON product_reviews;
DROP TABLE IF EXISTS product_reviews;
