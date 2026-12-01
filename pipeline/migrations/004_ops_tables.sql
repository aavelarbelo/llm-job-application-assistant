-- 004: ops layer. One row per DAG run with the funnel counters.
-- Counters are recomputed from raw/core by each task (SET, not increment), so re-running a
-- task does not inflate them.
CREATE TABLE IF NOT EXISTS ops.pipeline_runs (
    run_id               TEXT PRIMARY KEY,   -- Airflow run_id
    status               TEXT        NOT NULL DEFAULT 'running'
                             CHECK (status IN ('running', 'success', 'partial')),
    started_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at          TIMESTAMPTZ,
    ingest_mode          TEXT,
    pages_source         TEXT,
    prefilter_rules_version TEXT,
    prompt_version       TEXT,

    alerts_read          INTEGER,            -- emails read from the source in this run
    alerts_new           INTEGER,            -- of which not seen before
    jobs_extracted       INTEGER,            -- job mentions found in this run's new emails
    duplicates_removed   INTEGER,            -- breakdown in details->'duplicates'
    pages_fetched        INTEGER,
    discarded_prefilter  INTEGER,
    evaluated            INTEGER,
    score_ge_60          INTEGER,
    notified             INTEGER,
    errors               INTEGER,
    queued_backlog       INTEGER,            -- QUEUED jobs left for a later run (per-run cap)
    cost_usd             NUMERIC(10, 6),

    details              JSONB       NOT NULL DEFAULT '{}'::jsonb
);
