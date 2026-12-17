CREATE TABLE IF NOT EXISTS businesses (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    editor_id uuid REFERENCES editor_accounts (id) ON DELETE CASCADE,
    name text NOT NULL,
    website text NOT NULL,
    business_type text NOT NULL,
    city text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS businesses_owner_idx ON businesses (editor_id, created_at, id);

CREATE TABLE IF NOT EXISTS business_sources (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id uuid NOT NULL REFERENCES businesses (id) ON DELETE CASCADE,
    address text,
    kind text NOT NULL CHECK (kind IN ('html', 'pdf', 'paste')),
    read_at timestamptz NOT NULL DEFAULT now(),
    fingerprint text,
    title text NOT NULL,
    sentences text[] NOT NULL DEFAULT '{}',
    read_status text NOT NULL,
    warnings text[] NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS business_sources_business_idx ON business_sources (business_id);

CREATE TABLE IF NOT EXISTS business_facts (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id uuid NOT NULL REFERENCES businesses (id) ON DELETE CASCADE,
    category text NOT NULL,
    name text NOT NULL,
    standard_value jsonb NOT NULL,
    display_value text NOT NULL,
    status text NOT NULL CHECK (status IN
        ('found', 'confirmed', 'edited', 'added', 'removed', 'disagreement')),
    citations text[] NOT NULL CHECK (cardinality(citations) > 0),
    changed_at timestamptz NOT NULL DEFAULT now(),
    changed_by text NOT NULL
);
CREATE INDEX IF NOT EXISTS business_facts_business_idx ON business_facts (business_id);

CREATE TABLE IF NOT EXISTS fact_sheet_versions (
    business_id uuid NOT NULL REFERENCES businesses (id) ON DELETE CASCADE,
    version integer NOT NULL CHECK (version > 0),
    confirmed_at timestamptz NOT NULL DEFAULT now(),
    confirmed_by text NOT NULL,
    facts jsonb NOT NULL CHECK (jsonb_typeof(facts) = 'array'),
    PRIMARY KEY (business_id, version)
);
