-- Shared daily and rolling per-minute API-Football request ledger.
-- Apply manually to the LOCAL PostgreSQL database before running API scripts.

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

CREATE TABLE IF NOT EXISTS public.api_request_events (
    id BIGSERIAL PRIMARY KEY,
    provider TEXT NOT NULL,
    requested_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    endpoint TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_api_request_events_provider_time
    ON public.api_request_events (provider, requested_at DESC);

COMMENT ON TABLE public.api_request_usage IS
    'UTC daily request ledger. API-Football defaults to 90 requests per day for safety.';

COMMENT ON TABLE public.api_request_events IS
    'Timestamp ledger used to enforce the shared rolling 60-second API-Football request cap.';
