-- Shared daily API-Football request ledger.
-- Apply this migration manually to the LOCAL PostgreSQL database.
-- Do not run API-Football scripts until today's usage baseline is initialized.

CREATE TABLE IF NOT EXISTS public.api_request_usage (
    provider TEXT NOT NULL,
    usage_date DATE NOT NULL,
    requests_used INTEGER NOT NULL DEFAULT 0
        CHECK (requests_used >= 0),
    baseline_requests INTEGER NOT NULL DEFAULT 0
        CHECK (baseline_requests >= 0),
    daily_limit INTEGER NOT NULL DEFAULT 90
        CHECK (daily_limit > 0),
    last_endpoint TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT api_request_usage_pkey PRIMARY KEY (provider, usage_date)
);

COMMENT ON TABLE public.api_request_usage IS
    'UTC daily request ledger for external API providers; API-Football budget defaults to 90 to preserve a safety reserve.';
