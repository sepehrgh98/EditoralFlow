CREATE TABLE IF NOT EXISTS retrieval_cache (
    key text PRIMARY KEY,
    value jsonb NOT NULL,
    expires_at timestamptz NOT NULL
);

CREATE INDEX IF NOT EXISTS retrieval_cache_expiry_idx ON retrieval_cache (expires_at);

CREATE TABLE IF NOT EXISTS verdict_cache (
    key text PRIMARY KEY,
    value jsonb NOT NULL,
    expires_at timestamptz NOT NULL
);

CREATE INDEX IF NOT EXISTS verdict_cache_expiry_idx ON verdict_cache (expires_at);
