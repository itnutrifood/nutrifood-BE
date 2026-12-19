-- +goose Up
ALTER TABLE testimonials
ADD COLUMN subscription_plan_id uuid
CONSTRAINT testimonials_subscription_plan_id_fkey
REFERENCES subscription_plans(id) ON DELETE SET NULL;

CREATE INDEX testimonials_subscription_plan_public_order_idx
ON testimonials(subscription_plan_id, status, sort_order, created_at DESC, id DESC);

-- +goose Down
DROP INDEX IF EXISTS testimonials_subscription_plan_public_order_idx;

ALTER TABLE testimonials
DROP COLUMN IF EXISTS subscription_plan_id;
