"""ops.pipeline_runs: one row per DAG run.

Counters are recomputed from raw/core with the queries below, so they are correct whatever
order the tasks ran in and however many times each one was retried.
"""

from __future__ import annotations

import json
from typing import Any

PIPELINE_TASKS = (
    "ingest_alerts",
    "extract_jobs",
    "dedupe",
    "fetch_job_pages",
    "validate",
    "prefilter",
    "score_with_claude",
    "notify",
)


def start_run(cur, run_id: str, **fields: Any) -> None:
    cur.execute(
        "INSERT INTO ops.pipeline_runs (run_id) VALUES (%s) ON CONFLICT (run_id) DO NOTHING",
        (run_id,),
    )
    if fields:
        set_fields(cur, run_id, **fields)


def set_fields(cur, run_id: str, **fields: Any) -> None:
    cols = ", ".join(f"{name} = %s" for name in fields)
    cur.execute(
        f"UPDATE ops.pipeline_runs SET {cols} WHERE run_id = %s",  # noqa: S608 (names are code)
        (*fields.values(), run_id),
    )


def merge_details(cur, run_id: str, details: dict[str, Any]) -> None:
    cur.execute(
        "UPDATE ops.pipeline_runs SET details = details || %s::jsonb WHERE run_id = %s",
        (json.dumps(details), run_id),
    )


def mark_task_done(cur, run_id: str, task: str) -> None:
    """Record that a task finished, so report can tell a complete run from a partial one."""
    cur.execute(
        """UPDATE ops.pipeline_runs
              SET details = jsonb_set(
                    details, '{completed_tasks}',
                    (SELECT to_jsonb(array_agg(DISTINCT t ORDER BY t)) FROM (
                        SELECT jsonb_array_elements_text(
                                   COALESCE(details->'completed_tasks', '[]'::jsonb)) AS t
                        UNION SELECT %s) s))
            WHERE run_id = %s""",
        (task, run_id),
    )


COUNTERS_SQL = """
WITH s AS (
    SELECT js.job_id, j.first_seen_run_id
      FROM core.job_sightings js JOIN core.jobs j USING (job_id)
     WHERE js.run_id = %(run)s
)
SELECT
    (SELECT count(*) FROM s)                                              AS jobs_extracted,
    (SELECT count(*) - count(DISTINCT job_id) FROM s)                     AS repeated_in_run,
    (SELECT count(DISTINCT job_id) FROM s WHERE first_seen_run_id <> %(run)s)
                                                                          AS seen_in_previous_runs,
    (SELECT count(*) FROM core.jobs
      WHERE status = 'DUPLICATE' AND status_run_id = %(run)s)            AS same_company_title,
    (SELECT count(*) FROM core.jobs WHERE last_fetch_run_id = %(run)s)    AS pages_fetched,
    (SELECT count(*) FROM core.jobs
      WHERE status = 'DISCARDED' AND status_run_id = %(run)s)            AS discarded_prefilter,
    (SELECT count(*) FROM core.jobs
      WHERE status = 'ERROR' AND status_run_id = %(run)s)                AS errors,
    (SELECT count(*) FROM core.evaluations WHERE run_id = %(run)s)        AS evaluated,
    (SELECT count(*) FROM core.evaluations
      WHERE run_id = %(run)s AND score >= %(threshold)s)                  AS score_ge_60,
    (SELECT count(*) FROM core.jobs
      WHERE status = 'NOTIFIED' AND status_run_id = %(run)s)             AS notified,
    (SELECT coalesce(sum(cost_usd), 0) FROM core.evaluations
      WHERE run_id = %(run)s)                                             AS cost_usd,
    (SELECT count(*) FROM core.jobs WHERE status = 'QUEUED')              AS queued_backlog
"""


def compute_counters(cur, run_id: str, threshold: int) -> dict[str, Any]:
    cur.execute(COUNTERS_SQL, {"run": run_id, "threshold": threshold})
    row = dict(cur.fetchone())
    duplicates = {
        "repeated_in_run": row.pop("repeated_in_run"),
        "seen_in_previous_runs": row.pop("seen_in_previous_runs"),
        "same_company_title": row.pop("same_company_title"),
    }
    row["duplicates_removed"] = sum(duplicates.values())
    row["duplicates"] = duplicates
    return row


def refresh_counters(cur, run_id: str, threshold: int) -> dict[str, Any]:
    counters = compute_counters(cur, run_id, threshold)
    duplicates = counters.pop("duplicates")
    set_fields(cur, run_id, **counters)
    merge_details(cur, run_id, {"duplicates": duplicates})
    counters["duplicates"] = duplicates
    return counters
