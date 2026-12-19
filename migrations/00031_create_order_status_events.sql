-- +goose Up
CREATE TABLE order_status_events (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    order_id uuid NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    status varchar(32) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT order_status_events_status_valid CHECK (
        status IN (
            'pending',
            'confirmed',
            'preparing',
            'ready_for_delivery',
            'out_for_delivery',
            'delivered',
            'cancelled'
        )
    )
);

CREATE INDEX order_status_events_order_created_idx
ON order_status_events(order_id, created_at);

-- Every order starts as pending, so record that step at the order creation time.
INSERT INTO order_status_events (order_id, status, created_at)
SELECT o.id, 'pending', o.created_at
FROM orders AS o;

-- Earlier steps were not recorded; the current status is the best known point in time.
INSERT INTO order_status_events (order_id, status, created_at)
SELECT o.id, o.status, o.updated_at
FROM orders AS o
WHERE o.status <> 'pending';

-- +goose Down
DROP TABLE IF EXISTS order_status_events;
