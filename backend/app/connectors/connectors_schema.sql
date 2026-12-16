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

CREATE TABLE IF NOT EXISTS connector_tools (
    connection_id uuid NOT NULL REFERENCES connector_connections (id) ON DELETE CASCADE,
    remote_name text NOT NULL,
    description text NOT NULL,
    input_schema jsonb NOT NULL,
    fingerprint text NOT NULL,
    read_only_hint boolean NOT NULL,
    read_confirmed boolean NOT NULL DEFAULT false,
    enabled boolean NOT NULL DEFAULT false,
    needs_review boolean NOT NULL DEFAULT false,
    instruction_warning boolean NOT NULL DEFAULT false,
    PRIMARY KEY (connection_id, remote_name),
    CHECK (NOT read_confirmed OR read_only_hint)
);

ALTER TABLE connector_tools ADD COLUMN IF NOT EXISTS definition_current boolean NOT NULL DEFAULT true;

CREATE TABLE IF NOT EXISTS connector_proposals (
    id uuid PRIMARY KEY,
    message_id bigint NOT NULL REFERENCES assistant_messages (id) ON DELETE CASCADE,
    review_version integer NOT NULL,
    editor_id uuid REFERENCES editor_accounts (id) ON DELETE CASCADE,
    connection_id uuid NOT NULL,
    app text NOT NULL,
    tool text NOT NULL,
    fingerprint text NOT NULL,
    read_only_hint boolean NOT NULL,
    arguments_json text NOT NULL,
    arguments_hash text NOT NULL,
    nonce uuid NOT NULL,
    expires_at timestamptz NOT NULL,
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'running', 'succeeded', 'unconfirmed', 'dismissed')),
    read_private_content boolean NOT NULL,
    leak_warning boolean NOT NULL
);

CREATE INDEX IF NOT EXISTS connector_proposals_message_idx
    ON connector_proposals (message_id, id);
