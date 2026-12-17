CREATE TABLE IF NOT EXISTS reviews (
    id uuid PRIMARY KEY,
    status text NOT NULL CHECK (
        status IN ('queued', 'running', 'waiting_for_editor', 'revising', 'approved', 'rejected', 'failed')
    ),
    current_version integer NOT NULL CHECK (current_version > 0),
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);

ALTER TABLE reviews
    ADD COLUMN IF NOT EXISTS claimed_by uuid,
    ADD COLUMN IF NOT EXISTS heartbeat_at timestamptz,
    ADD COLUMN IF NOT EXISTS attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    ADD COLUMN IF NOT EXISTS last_error text,
    ADD COLUMN IF NOT EXISTS progress jsonb,
    ADD COLUMN IF NOT EXISTS progress_written_at timestamptz;

CREATE TABLE IF NOT EXISTS review_versions (
    review_id uuid NOT NULL REFERENCES reviews (id),
    version integer NOT NULL CHECK (version > 0),
    text text NOT NULL CHECK (text ~ '[^[:space:]]'),
    created_by text NOT NULL CHECK (created_by IN ('writer', 'ai')),
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (review_id, version)
);

CREATE TABLE IF NOT EXISTS editor_decisions (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    review_id uuid NOT NULL,
    version integer NOT NULL,
    action text NOT NULL CHECK (action IN ('approve', 'send_back', 'reject')),
    overrides jsonb NOT NULL DEFAULT '[]'::jsonb,
    notes text,
    editor_name text NOT NULL CHECK (editor_name ~ '[^[:space:]]'),
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (review_id, version) REFERENCES review_versions (review_id, version)
);

CREATE INDEX IF NOT EXISTS reviews_status_idx ON reviews (status);
CREATE INDEX IF NOT EXISTS editor_decisions_review_id_idx ON editor_decisions (review_id, id);


CREATE TABLE IF NOT EXISTS assistant_messages (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    review_id uuid NOT NULL REFERENCES reviews (id),
    question text NOT NULL CHECK (question ~ '[^[:space:]]'),
    response jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS assistant_messages_review_id_idx ON assistant_messages (review_id, id);

CREATE TABLE IF NOT EXISTS audit_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    actor text NOT NULL,
    action text NOT NULL,
    review_id uuid,
    version integer CHECK (version > 0),
    details jsonb NOT NULL DEFAULT '{}'::jsonb,
    ip_hash text
);

CREATE INDEX IF NOT EXISTS audit_events_review_idx ON audit_events (review_id, id DESC);
CREATE INDEX IF NOT EXISTS audit_events_action_idx ON audit_events (action, id DESC);
CREATE UNIQUE INDEX IF NOT EXISTS audit_events_injection_idx
    ON audit_events (review_id, version) WHERE action = 'injection_detected';

CREATE OR REPLACE FUNCTION reject_audit_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Audit events are append-only.' USING ERRCODE = '55000';
END
$$;

DROP TRIGGER IF EXISTS audit_events_append_only ON audit_events;
CREATE TRIGGER audit_events_append_only
    BEFORE UPDATE OR DELETE OR TRUNCATE ON audit_events
    FOR EACH STATEMENT EXECUTE FUNCTION reject_audit_mutation();

CREATE TABLE IF NOT EXISTS workspaces (
    id uuid PRIMARY KEY,
    token_hash text NOT NULL UNIQUE,
    expires_at timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS workspaces_expiration_idx ON workspaces (expires_at);
ALTER TABLE reviews ADD COLUMN IF NOT EXISTS workspace_id uuid REFERENCES workspaces (id);
CREATE INDEX IF NOT EXISTS reviews_workspace_idx ON reviews (workspace_id, created_at DESC);

CREATE TABLE IF NOT EXISTS admin_sessions (
    token_hash text PRIMARY KEY,
    expires_at timestamptz NOT NULL
);

CREATE TABLE IF NOT EXISTS demo_limit_key (
    singleton boolean PRIMARY KEY CHECK (singleton),
    secret uuid NOT NULL DEFAULT gen_random_uuid()
);
INSERT INTO demo_limit_key (singleton) VALUES (true) ON CONFLICT DO NOTHING;

CREATE TABLE IF NOT EXISTS demo_requests (
    bucket text NOT NULL,
    at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS demo_requests_bucket_time_idx ON demo_requests (bucket, at);
CREATE INDEX IF NOT EXISTS demo_requests_time_idx ON demo_requests (at);

CREATE TABLE IF NOT EXISTS editor_accounts (
    id uuid PRIMARY KEY,
    email text NOT NULL UNIQUE,
    password_hash text,
    disabled boolean NOT NULL DEFAULT false
);

CREATE TABLE IF NOT EXISTS editor_password_links (
    account_id uuid PRIMARY KEY REFERENCES editor_accounts (id) ON DELETE CASCADE,
    token_hash text NOT NULL UNIQUE,
    purpose text NOT NULL CHECK (purpose IN ('invite', 'reset')),
    expires_at timestamptz NOT NULL
);

CREATE TABLE IF NOT EXISTS editor_sessions (
    token_hash text PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES editor_accounts (id) ON DELETE CASCADE,
    expires_at timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS editor_sessions_account_idx ON editor_sessions (account_id);

ALTER TABLE workspaces ADD COLUMN IF NOT EXISTS editor_account_id uuid REFERENCES editor_accounts (id);
CREATE UNIQUE INDEX IF NOT EXISTS workspaces_editor_idx ON workspaces (editor_account_id);
ALTER TABLE reviews ADD COLUMN IF NOT EXISTS is_sample boolean NOT NULL DEFAULT false;
ALTER TABLE editor_decisions ADD COLUMN IF NOT EXISTS editor_account_id uuid REFERENCES editor_accounts (id);

CREATE INDEX IF NOT EXISTS audit_events_actor_idx ON audit_events (actor, id DESC);
CREATE INDEX IF NOT EXISTS audit_events_editor_target_idx
    ON audit_events (('editor:' || (details->>'editor_id')), id DESC);

ALTER TABLE editor_accounts ADD COLUMN IF NOT EXISTS created_at timestamptz
    NOT NULL DEFAULT CURRENT_TIMESTAMP;
CREATE INDEX IF NOT EXISTS editor_decisions_account_idx ON editor_decisions (editor_account_id)
    WHERE editor_account_id IS NOT NULL;

-- Append-only record of what each editor did with a finding. A null account is the local user.
CREATE TABLE IF NOT EXISTS editor_signals (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    editor_account_id uuid REFERENCES editor_accounts (id) ON DELETE CASCADE,
    review_id uuid NOT NULL,
    version integer NOT NULL,
    finding_ref text NOT NULL,
    action text NOT NULL CHECK (action IN ('dismissed', 'undone', 'kept', 'restored')),
    section text NOT NULL CHECK (section IN ('grammar', 'style')),
    category text,
    place text CHECK (place IN ('headline', 'quote', 'body')),
    quote text NOT NULL,
    reason text CHECK (reason IN ('not_an_error', 'house_exception', 'dont_care')),
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (review_id, version) REFERENCES review_versions (review_id, version) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS editor_signals_review_idx
    ON editor_signals (review_id, version, finding_ref, id DESC);
CREATE INDEX IF NOT EXISTS editor_signals_editor_idx ON editor_signals (editor_account_id, id);
-- Tables created before "restored" was added carry the shorter list.
ALTER TABLE editor_signals DROP CONSTRAINT IF EXISTS editor_signals_action_check;
ALTER TABLE editor_signals ADD CONSTRAINT editor_signals_action_check
    CHECK (action IN ('dismissed', 'undone', 'kept', 'restored'));

-- Habits learned from editor_signals by fixed rules. Active means active and not yet faded.
CREATE TABLE IF NOT EXISTS editor_preferences (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    editor_account_id uuid REFERENCES editor_accounts (id) ON DELETE CASCADE,
    section text NOT NULL CHECK (section IN ('grammar', 'style')),
    category text NOT NULL,
    place text NOT NULL CHECK (place IN ('headline', 'quote', 'body')),
    dismissed integer NOT NULL,
    total integer NOT NULL,
    reviews integer NOT NULL,
    active boolean NOT NULL,
    turned_on_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    fades_at timestamptz NOT NULL,
    UNIQUE NULLS NOT DISTINCT (editor_account_id, section, category, place)
);
-- forgotten_at: signals up to this moment no longer count. announced_*: where a new habit first
-- took effect, which is where the editor is told about it.
ALTER TABLE editor_preferences
    ADD COLUMN IF NOT EXISTS forgotten_at timestamptz,
    ADD COLUMN IF NOT EXISTS announced_review_id uuid,
    ADD COLUMN IF NOT EXISTS announced_version integer;

-- Findings that matched a habit when a draft version was checked.
CREATE TABLE IF NOT EXISTS grouped_findings (
    review_id uuid NOT NULL,
    version integer NOT NULL,
    finding_ref text NOT NULL,
    preference_id bigint NOT NULL REFERENCES editor_preferences (id) ON DELETE CASCADE,
    PRIMARY KEY (review_id, version, finding_ref),
    FOREIGN KEY (review_id, version) REFERENCES review_versions (review_id, version) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS grouped_findings_preference_idx ON grouped_findings (preference_id);

-- Verdict overrides with the claim they were about, shown as hints on similar claims.
CREATE TABLE IF NOT EXISTS editor_precedents (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    editor_account_id uuid REFERENCES editor_accounts (id) ON DELETE CASCADE,
    review_id uuid NOT NULL,
    version integer NOT NULL,
    claim_text text NOT NULL,
    ai_label text NOT NULL,
    label text NOT NULL,
    reason text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (review_id, version) REFERENCES review_versions (review_id, version) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS editor_precedents_editor_idx ON editor_precedents (editor_account_id, id);

-- Pending cards point into the saved question. Only confirmation writes a preference.
CREATE TABLE IF NOT EXISTS preference_cards (
    message_id bigint PRIMARY KEY REFERENCES assistant_messages(id) ON DELETE CASCADE,
    editor_account_id uuid REFERENCES editor_accounts(id) ON DELETE CASCADE,
    quote_start integer NOT NULL CHECK (quote_start >= 0),
    quote_length integer NOT NULL CHECK (quote_length BETWEEN 1 AND 200)
);
CREATE TABLE IF NOT EXISTS saved_preferences (
    message_id bigint PRIMARY KEY REFERENCES preference_cards(message_id) ON DELETE CASCADE,
    wording text NOT NULL CHECK (length(wording) BETWEEN 1 AND 200),
    saved_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- A review's current finding choices survive clearing cross-review learning.
CREATE TABLE IF NOT EXISTS review_finding_choices (
    editor_account_id uuid REFERENCES editor_accounts (id) ON DELETE CASCADE,
    review_id uuid NOT NULL,
    version integer NOT NULL,
    finding_ref text NOT NULL,
    action text NOT NULL,
    UNIQUE NULLS NOT DISTINCT (editor_account_id, review_id, version, finding_ref),
    FOREIGN KEY (review_id, version) REFERENCES review_versions (review_id, version) ON DELETE CASCADE
);
INSERT INTO review_finding_choices (editor_account_id, review_id, version, finding_ref, action)
SELECT DISTINCT ON (editor_account_id, review_id, version, finding_ref)
    editor_account_id, review_id, version, finding_ref, action
FROM editor_signals ORDER BY editor_account_id, review_id, version, finding_ref, id DESC
ON CONFLICT DO NOTHING;

CREATE TABLE IF NOT EXISTS memory_settings (
    editor_account_id uuid REFERENCES editor_accounts (id) ON DELETE CASCADE,
    paused boolean NOT NULL DEFAULT false,
    changed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE NULLS NOT DISTINCT (editor_account_id)
);
ALTER TABLE editor_preferences ADD COLUMN IF NOT EXISTS last_used_at timestamptz;
ALTER TABLE saved_preferences ADD COLUMN IF NOT EXISTS last_used_at timestamptz;
