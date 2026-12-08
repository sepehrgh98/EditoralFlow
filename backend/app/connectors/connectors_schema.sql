CREATE TABLE IF NOT EXISTS connector_connections (
    id uuid PRIMARY KEY,
    editor_id uuid REFERENCES editor_accounts (id) ON DELETE CASCADE,
    endpoint text NOT NULL,
    encrypted_tokens bytea,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS connector_connections_owner_idx
    ON connector_connections (editor_id, created_at, id);

ALTER TABLE connector_connections ADD COLUMN IF NOT EXISTS encrypted_registration bytea;
