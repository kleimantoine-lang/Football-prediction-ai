-- Shared daily and rolling per-minute API-Football request ledger.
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
    minute_requests_used INTEGER NOT NULL DEFAULT 0
        CHECK (minute_requests_used >= 0),
    minute_window_started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_endpoint TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT api_request_usage_pkey PRIMARY KEY (provider, usage_date)
);

COMMENT ON TABLE public.api_request_usage IS
    'UTC daily and rolling per-minute request ledger; API-Football defaults to 90/day and 8/minute for safety.';
