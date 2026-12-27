-- Add stable API-Football identifiers without changing existing match/team rows.
-- Safe to apply more than once. Existing identifiers remain NULL until an audited backfill.

ALTER TABLE public.teams
    ADD COLUMN IF NOT EXISTS api_team_id BIGINT;

ALTER TABLE public.matches
    ADD COLUMN IF NOT EXISTS api_fixture_id BIGINT;

CREATE UNIQUE INDEX IF NOT EXISTS uq_teams_api_team_id
    ON public.teams (api_team_id)
    WHERE api_team_id IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS uq_matches_api_fixture_id
    ON public.matches (api_fixture_id)
    WHERE api_fixture_id IS NOT NULL;

COMMENT ON COLUMN public.teams.api_team_id IS
    'Stable team identifier from API-Football; NULL until verified mapping.';
COMMENT ON COLUMN public.matches.api_fixture_id IS
    'Stable fixture identifier from API-Football; NULL until verified mapping.';
