-- Read-only diagnostics for the dual-engine queue.

SELECT job_id, run_id, kind, engine, status, claimed_by, attempt_count,
       lease_expires_at, report_object_key, notification_status, error, updated_at
FROM jobs
ORDER BY updated_at DESC
LIMIT 30;

SELECT r.run_id, r.status AS run_status,
       jsonb_object_agg(j.engine, j.status ORDER BY j.engine) AS engines,
       r.created_at, r.completed_at
FROM research_runs r
JOIN jobs j ON j.run_id = r.run_id
GROUP BY r.run_id, r.status, r.created_at, r.completed_at
HAVING r.status NOT IN ('completed', 'failed')
ORDER BY r.created_at DESC;

SELECT job_id, run_id, engine, status, attempt_count, lease_expires_at, error
FROM jobs
WHERE status = 'running' AND lease_expires_at < now()
ORDER BY lease_expires_at;

SELECT job_id, run_id, engine, report_object_key, markdown_object_key,
       notification_attempts, notify_after
FROM jobs
WHERE status = 'completed' AND notification_status = 'pending'
ORDER BY notify_after;

-- Retry a failed engine job only after checking its per-job log and input.
-- UPDATE jobs
-- SET status = 'pending', claimed_by = NULL, claimed_at = NULL,
--     lease_expires_at = NULL, error = NULL, available_at = now(),
--     updated_at = now()
-- WHERE job_id = 'research:RUN_ID:ollama'
--   AND engine = 'ollama' AND status = 'failed';



/* Reset failed job and its associated research run */
-- UPDATE jobs
-- SET status = 'pending',
--     claimed_by = NULL,
--     claimed_at = NULL,
--     error = NULL,
--     updated_at = now()
-- WHERE job_id = 'research:2026-12-21-044523'
--   AND status = 'failed';

-- /* Reset associated research run */
-- UPDATE research_runs
-- SET status = 'collecting',
--     completed_at = NULL
-- WHERE run_id = '2026-12-21-044523';