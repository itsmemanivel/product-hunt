/* Reset failed job and its associated research run */
UPDATE jobs
SET status = 'pending',
    claimed_by = NULL,
    claimed_at = NULL,
    error = NULL,
    updated_at = now()
WHERE job_id = 'research:2026-12-21-044523'
  AND status = 'failed';

/* Reset associated research run */
UPDATE research_runs
SET status = 'collecting',
    completed_at = NULL
WHERE run_id = '2026-12-21-044523';