-- Carefully reviewed correction for the 28 unresolved assists in Strasbourg–Toulouse.
-- Evidence: data/player_event_audit/fixture_events.jsonl (fixture 1213978),
-- data/player_event_audit/player_event_comparison.csv and fixture_match_mapping.csv.
-- The event feed records all 3 goals, with assists credited to provider player IDs
-- 335056 (Diego Moreira) and 325594 (Félix Lemaréchal). Neither is among the
-- 28 NULL-assist observations. No other assist is present in the recorded goal events.
--
-- This script changes ONLY assists NULL -> 0 for this one fixture and known appearances.
-- It also synchronizes raw_values/field_status and writes one audit row per correction.
-- It aborts without changing data unless exactly 28 matching rows are found.
-- Requires migrations/20261212_01_data_quality_manager.sql to have been applied.

BEGIN;

DO $$
DECLARE
    v_match_id BIGINT := 20892; -- mapped PostgreSQL match for fixture 1213978
    v_fixture_id BIGINT := 1213978;
    v_count INTEGER;
    r RECORD;
BEGIN
    IF to_regclass('public.data_change_log') IS NULL THEN
        RAISE EXCEPTION 'data_change_log is missing; apply the audit migration first';
    END IF;

    SELECT COUNT(*)
      INTO v_count
      FROM public.player_match_stats
     WHERE match_id = v_match_id
       AND provider_fixture_id = v_fixture_id
       AND minutes > 0
       AND assists IS NULL;

    IF v_count <> 28 THEN
        RAISE EXCEPTION
            'Safety stop: expected exactly 28 unresolved assists for fixture %, found %; no rows changed',
            v_fixture_id, v_count;
    END IF;

    FOR r IN
        SELECT id, assists, raw_values, field_status
          FROM public.player_match_stats
         WHERE match_id = v_match_id
           AND provider_fixture_id = v_fixture_id
           AND minutes > 0
           AND assists IS NULL
         ORDER BY id
         FOR UPDATE
    LOOP
        INSERT INTO public.data_change_log
            (table_name, record_id, field_name, old_value, new_value, reason, changed_by)
        VALUES
            (
                'player_match_stats',
                r.id,
                'assists',
                'null'::jsonb,
                '0'::jsonb,
                'Fixture 1213978 Strasbourg-Toulouse (2025-03-16): offline event audit lists all 3 goals and 2 credited assists (player IDs 335056 and 325594); this observation is not either credited assister. NULL resolved to 0 from the recorded complete goal-event list.',
                'OpenAI-assisted review; user-authorized'
            );

        UPDATE public.player_match_stats
           SET assists = 0,
               raw_values = jsonb_set(COALESCE(r.raw_values, '{}'::jsonb), '{assists}', '0'::jsonb, TRUE),
               field_status = jsonb_set(COALESCE(r.field_status, '{}'::jsonb), '{assists}', '"verified_zero"'::jsonb, TRUE),
               updated_at = NOW()
         WHERE id = r.id;
    END LOOP;

    RAISE NOTICE 'Corrected % assists observations for fixture %.', v_count, v_fixture_id;
END
$$;

-- Verify the result before committing. The transaction is rolled back automatically
-- if the DO block raises an exception.
SELECT
    COUNT(*) AS remaining_null_assists
FROM public.player_match_stats
WHERE match_id = 20892
  AND provider_fixture_id = 1213978
  AND minutes > 0
  AND assists IS NULL;

SELECT
    COUNT(*) AS corrected_zero_assists
FROM public.player_match_stats
WHERE match_id = 20892
  AND provider_fixture_id = 1213978
  AND minutes > 0
  AND assists = 0;

SELECT COUNT(*) AS audit_entries
FROM public.data_change_log
WHERE table_name = 'player_match_stats'
  AND field_name = 'assists'
  AND reason LIKE 'Fixture 1213978 Strasbourg-Toulouse%';

COMMIT;
