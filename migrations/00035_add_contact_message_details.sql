-- +goose Up
ALTER TABLE contact_messages
ADD COLUMN topic varchar(32) NOT NULL DEFAULT 'general',
ADD COLUMN company varchar(255),
ADD COLUMN phone varchar(16);

ALTER TABLE contact_messages
ADD CONSTRAINT contact_messages_topic_valid CHECK (
    topic IN ('general', 'corporate_quote', 'support', 'feedback')
),
ADD CONSTRAINT contact_messages_company_not_blank CHECK (
    company IS NULL OR btrim(company) <> ''
),
ADD CONSTRAINT contact_messages_phone_e164 CHECK (
    phone IS NULL OR phone ~ '^\+[1-9][0-9]{7,14}$'
);

CREATE INDEX contact_messages_topic_created_at_idx
ON contact_messages(topic, created_at DESC, id DESC);

-- +goose Down
DROP INDEX IF EXISTS contact_messages_topic_created_at_idx;

ALTER TABLE contact_messages
DROP CONSTRAINT IF EXISTS contact_messages_phone_e164,
DROP CONSTRAINT IF EXISTS contact_messages_company_not_blank,
DROP CONSTRAINT IF EXISTS contact_messages_topic_valid;

ALTER TABLE contact_messages
DROP COLUMN IF EXISTS phone,
DROP COLUMN IF EXISTS company,
DROP COLUMN IF EXISTS topic;
