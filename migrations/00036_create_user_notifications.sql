-- +goose Up
CREATE TABLE user_notifications (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind varchar(32) NOT NULL,
    title jsonb NOT NULL,
    body jsonb NOT NULL,
    data jsonb NOT NULL DEFAULT '{}'::jsonb,
    read_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT user_notifications_kind_valid CHECK (
        kind IN ('order_placed', 'order_status_changed')
    ),
    CONSTRAINT user_notifications_title_is_object CHECK (jsonb_typeof(title) = 'object'),
    CONSTRAINT user_notifications_title_has_supported_keys CHECK (
        title ? 'HY-AM'
        AND title ? 'EN-US'
        AND title ? 'RU-RU'
        AND title - 'HY-AM' - 'EN-US' - 'RU-RU' = '{}'::jsonb
    ),
    CONSTRAINT user_notifications_title_values_not_blank CHECK (
        jsonb_typeof(title -> 'HY-AM') = 'string'
        AND btrim(title ->> 'HY-AM') <> ''
        AND jsonb_typeof(title -> 'EN-US') = 'string'
        AND btrim(title ->> 'EN-US') <> ''
        AND jsonb_typeof(title -> 'RU-RU') = 'string'
        AND btrim(title ->> 'RU-RU') <> ''
    ),
    CONSTRAINT user_notifications_body_is_object CHECK (jsonb_typeof(body) = 'object'),
    CONSTRAINT user_notifications_body_has_supported_keys CHECK (
        body ? 'HY-AM'
        AND body ? 'EN-US'
        AND body ? 'RU-RU'
        AND body - 'HY-AM' - 'EN-US' - 'RU-RU' = '{}'::jsonb
    ),
    CONSTRAINT user_notifications_body_values_not_blank CHECK (
        jsonb_typeof(body -> 'HY-AM') = 'string'
        AND btrim(body ->> 'HY-AM') <> ''
        AND jsonb_typeof(body -> 'EN-US') = 'string'
        AND btrim(body ->> 'EN-US') <> ''
        AND jsonb_typeof(body -> 'RU-RU') = 'string'
        AND btrim(body ->> 'RU-RU') <> ''
    ),
    CONSTRAINT user_notifications_data_is_object CHECK (jsonb_typeof(data) = 'object')
);

-- Inbox listing: the current user's notifications, newest first.
CREATE INDEX user_notifications_user_created_idx
ON user_notifications(user_id, created_at DESC, id DESC);

-- Bell badge: count and bulk-mark only the unread rows.
CREATE INDEX user_notifications_user_unread_idx
ON user_notifications(user_id)
WHERE read_at IS NULL;

-- +goose Down
DROP TABLE IF EXISTS user_notifications;
