-- #368: observable list/detail dedupe metrics per night keyword job.
-- Explicit/manual migration for the isolated crawler DB only. NEVER applied at startup.
-- Additive columns only: no existing column or constraint changes, so an older deployed
-- crawler keeps working against this schema (the new columns stay NULL).
BEGIN;
DO $$ BEGIN
 IF current_database() <> 'ai_career_crawler_training' THEN
  RAISE EXCEPTION 'Dedicated ai_career_crawler_training database required';
 END IF;
 IF to_regclass('crawler_training.night_job_results') IS NULL THEN
  RAISE EXCEPTION 'Apply 0012 first';
 END IF;
END $$;

-- Why these four and not only the existing counters:
--   list_seen / list_unique            -> same-page repetition at the list stage
--   detail_skipped_duplicate           -> detail requests avoided by the cross-keyword skip
--   detail_fetched                     -> detail requests actually made
-- The existing columns already carry the rest of the #368 before/after set:
--   inserted = unique_insert, updated = existing_changed, http_requests = API request volume.
-- `duplicates` keeps its previous combined meaning (same-batch repeats + early skips) so
-- existing reports and tests are unaffected; detail_skipped_duplicate is the separable part.
ALTER TABLE crawler_training.night_job_results
 ADD COLUMN IF NOT EXISTS list_seen integer CHECK (list_seen >= 0),
 ADD COLUMN IF NOT EXISTS list_unique integer CHECK (list_unique >= 0),
 ADD COLUMN IF NOT EXISTS detail_skipped_duplicate integer CHECK (detail_skipped_duplicate >= 0),
 ADD COLUMN IF NOT EXISTS detail_fetched integer CHECK (detail_fetched >= 0);

COMMENT ON COLUMN crawler_training.night_job_results.list_seen IS
 '#368 canonical detail links the search page offered within the examined scope, before dedupe';
COMMENT ON COLUMN crawler_training.night_job_results.list_unique IS
 '#368 distinct canonical external ids among list_seen';
COMMENT ON COLUMN crawler_training.night_job_results.detail_skipped_duplicate IS
 '#368 detail requests skipped because a finished job of the same night already fetched the id';
COMMENT ON COLUMN crawler_training.night_job_results.detail_fetched IS
 '#368 detail requests actually made by this job';

COMMIT;
