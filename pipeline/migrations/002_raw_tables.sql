-- 002: raw layer. Rows are inserted once and not modified, so any job can be re-parsed,
-- re-deduplicated or re-scored later from the original inputs.

-- One row per alert email. message_id (the RFC 5322 Message-ID, or the Gmail id) is the
-- natural key: reading the same email twice does not create a second row.
CREATE TABLE IF NOT EXISTS raw.alert_emails (
    id              BIGSERIAL PRIMARY KEY,
    message_id      TEXT        NOT NULL UNIQUE,
    source          TEXT        NOT NULL CHECK (source IN ('eml', 'gmail')),
    source_ref      TEXT,                    -- file name or Gmail message id
    subject         TEXT,
    sent_at         TIMESTAMPTZ,
    raw_message     BYTEA       NOT NULL,    -- full MIME message, as received
    content_sha256  TEXT        NOT NULL,
    ingested_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    ingested_run_id TEXT        NOT NULL,
    extracted_at    TIMESTAMPTZ,             -- set by extract_jobs
    extracted_run_id TEXT
);

-- One row per distinct page content per job. Fetching the same unchanged page again does not
-- add a row (unique on job_id + hash); it only updates last_fetched_at.
CREATE TABLE IF NOT EXISTS raw.job_pages (
    id               BIGSERIAL PRIMARY KEY,
    job_id           TEXT        NOT NULL,
    url              TEXT        NOT NULL,
    http_status      INTEGER,
    content          TEXT        NOT NULL,   -- may be empty: that is what validate catches
    content_sha256   TEXT        NOT NULL,
    first_fetched_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_fetched_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    run_id           TEXT        NOT NULL,
    UNIQUE (job_id, content_sha256)
);

-- One row per Claude API call, successful or not. The response is stored before it is parsed,
-- so a response that fails validation is still available for audit.
CREATE TABLE IF NOT EXISTS raw.llm_responses (
    id             BIGSERIAL PRIMARY KEY,
    job_id         TEXT        NOT NULL,
    run_id         TEXT        NOT NULL,
    model          TEXT        NOT NULL,
    prompt_version TEXT        NOT NULL,
    request_json   JSONB       NOT NULL,     -- without the API key; the profile is referenced by hash
    response_json  JSONB,                    -- full API response body (null if the call failed)
    http_status    INTEGER,
    error          TEXT,
    duration_ms    INTEGER,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_job_pages_job_id ON raw.job_pages (job_id);
CREATE INDEX IF NOT EXISTS ix_llm_responses_job_id ON raw.llm_responses (job_id);
