-- 003: core layer.

-- One row per LinkedIn job id. The status column is the job's position in the pipeline:
--
--   NEW --dedupe--> DUPLICATE (terminal)
--               \-> TO_FETCH --fetch--> FETCHED --validate--> VALID --prefilter--> QUEUED --score--> EVALUATED --notify--> NOTIFIED
--                           \-> ERROR            \-> ERROR       \-> DISCARDED           \-> ERROR
--                                                 \-> DUPLICATE (same company + title, seen on the page)
--
-- A job is only "processed" once it is EVALUATED (or reached a terminal DUPLICATE/DISCARDED).
-- ERROR rows from fetch/validate are retried by fetch_job_pages up to a fixed number of attempts.
CREATE TABLE IF NOT EXISTS core.jobs (
    job_id             TEXT PRIMARY KEY,
    link               TEXT        NOT NULL,
    status             TEXT        NOT NULL DEFAULT 'NEW' CHECK (status IN (
                           'NEW', 'DUPLICATE', 'TO_FETCH', 'FETCHED', 'VALID',
                           'DISCARDED', 'QUEUED', 'EVALUATED', 'NOTIFIED', 'ERROR')),
    status_reason      TEXT,                 -- e.g. 'missing_description', 'title: Senior ...'
    error_stage        TEXT CHECK (error_stage IN ('fetch', 'validate', 'score', 'notify')),
    status_run_id      TEXT,                 -- run that set the current status
    duplicate_of       TEXT REFERENCES core.jobs (job_id),

    -- As read from the alert email (first sighting).
    email_title        TEXT,
    email_company      TEXT,
    email_location     TEXT,

    -- As read from the job page (authoritative once validated).
    title              TEXT,
    company            TEXT,
    location           TEXT,
    work_model         TEXT CHECK (work_model IN ('remote', 'hybrid', 'on_site', 'unknown')),
    seniority_level    TEXT,
    employment_type    TEXT,
    description        TEXT,
    is_closed          BOOLEAN,

    -- Deduplication: sha256 of normalised company + normalised title, computed twice:
    -- from the email (before fetching, to save requests) and from the page (after fetching).
    dedupe_key         TEXT,
    page_dedupe_key    TEXT,

    -- Fetch bookkeeping.
    fetch_attempts     INTEGER     NOT NULL DEFAULT 0,
    last_fetch_run_id  TEXT,
    last_http_status   INTEGER,
    last_page_id       BIGINT REFERENCES raw.job_pages (id),

    prefilter_rules_version TEXT,

    first_seen_run_id  TEXT        NOT NULL,
    first_seen_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_jobs_status ON core.jobs (status);
CREATE INDEX IF NOT EXISTS ix_jobs_dedupe_key ON core.jobs (dedupe_key);
CREATE INDEX IF NOT EXISTS ix_jobs_page_dedupe_key ON core.jobs (page_dedupe_key);

-- Every time a job id appears in an alert email. The same job can appear in many emails;
-- this table keeps that history while core.jobs keeps one row per job.
CREATE TABLE IF NOT EXISTS core.job_sightings (
    alert_email_id BIGINT      NOT NULL REFERENCES raw.alert_emails (id),
    job_id         TEXT        NOT NULL REFERENCES core.jobs (job_id),
    position       INTEGER     NOT NULL,     -- order inside the email
    email_title    TEXT,
    email_company  TEXT,
    email_location TEXT,
    run_id         TEXT        NOT NULL,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (alert_email_id, job_id)
);

CREATE INDEX IF NOT EXISTS ix_job_sightings_run ON core.job_sightings (run_id);

-- One row per successful, schema-valid evaluation. Unique per job + prompt version + model,
-- so re-running a task does not duplicate it, but a new prompt version can re-score a job.
CREATE TABLE IF NOT EXISTS core.evaluations (
    id                    BIGSERIAL PRIMARY KEY,
    job_id                TEXT        NOT NULL REFERENCES core.jobs (job_id),
    run_id                TEXT        NOT NULL,
    llm_response_id       BIGINT      NOT NULL REFERENCES raw.llm_responses (id),
    model                 TEXT        NOT NULL,
    prompt_version        TEXT        NOT NULL,
    profile_sha256        TEXT        NOT NULL,
    score                 INTEGER     NOT NULL CHECK (score BETWEEN 0 AND 100),
    recommendation        TEXT,
    summary               TEXT,
    met_requirements      JSONB,
    gaps                  JSONB,
    gap_categories        TEXT[],
    role_family           TEXT,
    language              TEXT,
    cv_text               TEXT,
    cover_letter_text     TEXT,
    to_confirm            JSONB,
    input_tokens          INTEGER,
    output_tokens         INTEGER,
    cache_read_tokens     INTEGER,
    cache_creation_tokens INTEGER,
    cost_usd              NUMERIC(10, 6),
    duration_ms           INTEGER,
    notified_at           TIMESTAMPTZ,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (job_id, prompt_version, model)
);

CREATE INDEX IF NOT EXISTS ix_evaluations_run ON core.evaluations (run_id);
