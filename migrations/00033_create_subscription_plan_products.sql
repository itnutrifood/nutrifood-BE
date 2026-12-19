-- +goose Up
CREATE TABLE subscription_plan_products (
    subscription_plan_id uuid NOT NULL REFERENCES subscription_plans(id) ON DELETE CASCADE,
    product_id uuid NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    position integer NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (subscription_plan_id, product_id),
    CONSTRAINT subscription_plan_products_position_positive CHECK (position > 0),
    CONSTRAINT subscription_plan_products_plan_position_key UNIQUE (
        subscription_plan_id,
        position
    )
);

CREATE INDEX subscription_plan_products_product_id_idx
ON subscription_plan_products(product_id);

-- +goose Down
DROP TABLE IF EXISTS subscription_plan_products;
