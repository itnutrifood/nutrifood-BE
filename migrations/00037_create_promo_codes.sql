-- +goose Up
CREATE TABLE promo_codes (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    code varchar(64) NOT NULL UNIQUE,
    discount_type varchar(16) NOT NULL,
    discount_value numeric(10, 2) NOT NULL,
    max_discount_amount numeric(10, 2),
    min_subtotal numeric(10, 2),
    starts_at timestamptz,
    ends_at timestamptz,
    max_redemptions integer,
    max_redemptions_per_user integer,
    is_active boolean NOT NULL DEFAULT true,
    description text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    -- Codes are stored uppercase so a lookup of the uppercased input is case-insensitive.
    CONSTRAINT promo_codes_code_format CHECK (code ~ '^[A-Z0-9_-]{3,64}$'),
    CONSTRAINT promo_codes_discount_type_valid CHECK (discount_type IN ('percent', 'fixed')),
    CONSTRAINT promo_codes_discount_value_positive CHECK (discount_value > 0),
    CONSTRAINT promo_codes_percent_at_most_100 CHECK (
        discount_type <> 'percent' OR discount_value <= 100
    ),
    CONSTRAINT promo_codes_max_discount_amount_positive CHECK (
        max_discount_amount IS NULL OR max_discount_amount > 0
    ),
    CONSTRAINT promo_codes_max_discount_amount_percent_only CHECK (
        max_discount_amount IS NULL OR discount_type = 'percent'
    ),
    CONSTRAINT promo_codes_min_subtotal_non_negative CHECK (
        min_subtotal IS NULL OR min_subtotal >= 0
    ),
    CONSTRAINT promo_codes_validity_window CHECK (
        starts_at IS NULL OR ends_at IS NULL OR ends_at > starts_at
    ),
    CONSTRAINT promo_codes_max_redemptions_positive CHECK (
        max_redemptions IS NULL OR max_redemptions > 0
    ),
    CONSTRAINT promo_codes_max_redemptions_per_user_positive CHECK (
        max_redemptions_per_user IS NULL OR max_redemptions_per_user > 0
    ),
    CONSTRAINT promo_codes_description_not_blank CHECK (
        description IS NULL OR btrim(description) <> ''
    )
);

CREATE TRIGGER promo_codes_set_updated_at
BEFORE UPDATE ON promo_codes
FOR EACH ROW
EXECUTE FUNCTION set_updated_at();

CREATE TABLE promo_code_redemptions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    -- A redeemed code cannot be deleted; admins deactivate it instead.
    promo_code_id uuid NOT NULL REFERENCES promo_codes(id) ON DELETE RESTRICT,
    user_id uuid NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    order_id uuid NOT NULL UNIQUE REFERENCES orders(id) ON DELETE CASCADE,
    discount_amount numeric(14, 2) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT promo_code_redemptions_discount_non_negative CHECK (discount_amount >= 0)
);

-- Serves both the total count per code (leading column) and the count per code and user.
CREATE INDEX promo_code_redemptions_code_user_idx
ON promo_code_redemptions(promo_code_id, user_id);

ALTER TABLE orders
    ADD COLUMN promo_code_id uuid REFERENCES promo_codes(id) ON DELETE SET NULL,
    ADD COLUMN promo_code varchar(64),
    ADD COLUMN discount_amount numeric(14, 2) NOT NULL DEFAULT 0,
    ADD CONSTRAINT orders_discount_amount_valid CHECK (
        discount_amount >= 0 AND discount_amount <= subtotal
    ),
    ADD CONSTRAINT orders_promo_code_snapshot_present CHECK (
        promo_code_id IS NULL OR promo_code IS NOT NULL
    );

-- The discount is part of the total. Drop and re-add the generated column instead of
-- ALTER COLUMN ... SET EXPRESSION so this also runs on PostgreSQL versions before 17.
-- No index, view, or constraint depends on orders.total.
ALTER TABLE orders DROP COLUMN total;
ALTER TABLE orders
    ADD COLUMN total numeric(14, 2)
    GENERATED ALWAYS AS (subtotal - discount_amount + delivery_fee) STORED;

-- +goose Down
ALTER TABLE orders DROP COLUMN total;
ALTER TABLE orders
    ADD COLUMN total numeric(14, 2) GENERATED ALWAYS AS (subtotal + delivery_fee) STORED;

ALTER TABLE orders
    DROP CONSTRAINT IF EXISTS orders_promo_code_snapshot_present,
    DROP CONSTRAINT IF EXISTS orders_discount_amount_valid,
    DROP COLUMN IF EXISTS discount_amount,
    DROP COLUMN IF EXISTS promo_code,
    DROP COLUMN IF EXISTS promo_code_id;

DROP TABLE IF EXISTS promo_code_redemptions;
DROP TRIGGER IF EXISTS promo_codes_set_updated_at ON promo_codes;
DROP TABLE IF EXISTS promo_codes;
