"""The pipeline steps. Each function is one Airflow task and can run on its own.

Rules every task follows, so that any task can be retried or the whole DAG run twice:
  - Work is selected by status in core.jobs (or extracted_at in raw.alert_emails), not passed
    between tasks. A task only picks up rows that are still in its input state.
  - Inserts use natural keys with ON CONFLICT (message_id, job_id, job_id + page hash).
  - Counters are recomputed from the tables (see runs.py), never incremented.
"""

from __future__ import annotations

import hashlib
import logging
from datetime import UTC, datetime
from typing import Any

from jobpipe import runs
from jobpipe.config import Settings
from jobpipe.db import connect
from jobpipe.extract import canonical_link, extract_mentions
from jobpipe.normalize import dedupe_key
from jobpipe.pages import FetchBlocked, detect_work_model, get_page_source, parse_job_page
from jobpipe.prefilter import apply_prefilter, load_rules
from jobpipe.sources import get_source
from jobpipe.validate import validate_page

log = logging.getLogger(__name__)

# Statuses a job can be the "original" of a duplicate in. ERROR is excluded so that a broken
# first copy does not hide a working second copy of the same role.
_CANONICAL_STATUSES = (
    "TO_FETCH",
    "FETCHED",
    "VALID",
    "QUEUED",
    "EVALUATED",
    "NOTIFIED",
    "DISCARDED",
)
_CANONICAL_AFTER_FETCH = ("VALID", "QUEUED", "EVALUATED", "NOTIFIED", "DISCARDED")


def _set_status(
    cur,
    job_id: str,
    run_id: str,
    status: str,
    reason: str | None = None,
    error_stage: str | None = None,
    **extra: Any,
) -> None:
    fields = {
        "status": status,
        "status_reason": reason,
        "error_stage": error_stage,
        "status_run_id": run_id,
        **extra,
    }
    cols = ", ".join(f"{name} = %s" for name in fields)
    cur.execute(
        f"UPDATE core.jobs SET {cols}, updated_at = now() WHERE job_id = %s",  # noqa: S608
        (*fields.values(), job_id),
    )


# --------------------------------------------------------------------------------------
# 1. ingest_alerts
# --------------------------------------------------------------------------------------


def ingest_alerts(run_id: str, settings: Settings) -> dict[str, int]:
    source = get_source(settings.ingest_mode, settings.alerts_eml_dir, settings.gmail_label)
    alerts = source.read()
    rules_version = load_rules(settings.prefilter_rules_path).version
    with connect(settings.db_url) as conn, conn.cursor() as cur:
        runs.start_run(
            cur,
            run_id,
            ingest_mode=settings.ingest_mode,
            pages_source=settings.pages_source,
            prefilter_rules_version=rules_version,
        )
        for alert in alerts:
            cur.execute(
                """INSERT INTO raw.alert_emails
                       (message_id, source, source_ref, subject, sent_at, raw_message,
                        content_sha256, ingested_run_id)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (message_id) DO NOTHING""",
                (
                    alert.message_id,
                    alert.source,
                    alert.source_ref,
                    alert.subject,
                    alert.sent_at,
                    alert.raw_message,
                    alert.sha256,
                    run_id,
                ),
            )
        cur.execute(
            "SELECT count(*) AS n FROM raw.alert_emails WHERE ingested_run_id = %s", (run_id,)
        )
        alerts_new = cur.fetchone()["n"]
        runs.set_fields(cur, run_id, alerts_read=len(alerts), alerts_new=alerts_new)
        runs.mark_task_done(cur, run_id, "ingest_alerts")
    log.info("Alerts read: %d, new: %d", len(alerts), alerts_new)
    return {"alerts_read": len(alerts), "alerts_new": alerts_new}


# --------------------------------------------------------------------------------------
# 2. extract_jobs
# --------------------------------------------------------------------------------------


def extract_jobs(run_id: str, settings: Settings) -> dict[str, int]:
    mentions_total = 0
    failures: list[str] = []
    without_jobs: list[str] = []
    with connect(settings.db_url) as conn, conn.cursor() as cur:
        runs.start_run(cur, run_id)
        cur.execute(
            """SELECT id, message_id, raw_message FROM raw.alert_emails
                WHERE extracted_at IS NULL ORDER BY id FOR UPDATE"""
        )
        for email_row in cur.fetchall():
            try:
                mentions = extract_mentions(bytes(email_row["raw_message"]))
            except Exception:  # one unreadable email must not block the others
                log.exception("Could not parse alert %s", email_row["message_id"])
                failures.append(email_row["message_id"])
                mentions = []
            if not mentions and email_row["message_id"] not in failures:
                without_jobs.append(email_row["message_id"])
            for m in mentions:
                cur.execute(
                    """INSERT INTO core.jobs
                           (job_id, link, email_title, email_company, email_location,
                            first_seen_run_id, status_run_id)
                       VALUES (%s, %s, %s, %s, %s, %s, %s)
                       ON CONFLICT (job_id) DO UPDATE SET
                           last_seen_at = now(),
                           email_title = COALESCE(core.jobs.email_title, EXCLUDED.email_title),
                           email_company = COALESCE(core.jobs.email_company,
                                                    EXCLUDED.email_company),
                           email_location = COALESCE(core.jobs.email_location,
                                                     EXCLUDED.email_location)""",
                    (
                        m.job_id,
                        canonical_link(m.job_id),
                        m.title,
                        m.company,
                        m.location,
                        run_id,
                        run_id,
                    ),
                )
                cur.execute(
                    """INSERT INTO core.job_sightings
                           (alert_email_id, job_id, position, email_title, email_company,
                            email_location, run_id)
                       VALUES (%s, %s, %s, %s, %s, %s, %s)
                       ON CONFLICT (alert_email_id, job_id) DO NOTHING""",
                    (email_row["id"], m.job_id, m.position, m.title, m.company, m.location, run_id),
                )
            mentions_total += len(mentions)
            cur.execute(
                """UPDATE raw.alert_emails SET extracted_at = now(), extracted_run_id = %s
                    WHERE id = %s""",
                (run_id, email_row["id"]),
            )
        if failures or without_jobs:
            runs.merge_details(
                cur, run_id, {"extract_failures": failures, "alerts_without_jobs": without_jobs}
            )
        runs.refresh_counters(cur, run_id, settings.score_threshold)
        runs.mark_task_done(cur, run_id, "extract_jobs")
    log.info("Job mentions extracted: %d (unreadable emails: %d)", mentions_total, len(failures))
    return {"mentions": mentions_total, "unreadable_emails": len(failures)}


# --------------------------------------------------------------------------------------
# 3. dedupe
# --------------------------------------------------------------------------------------


def _find_original(cur, key: str, job_id: str, statuses: tuple[str, ...]) -> str | None:
    cur.execute(
        """SELECT job_id FROM core.jobs
            WHERE %s IN (dedupe_key, page_dedupe_key) AND job_id <> %s AND status IN %s
            ORDER BY first_seen_at, job_id LIMIT 1""",
        (key, job_id, statuses),
    )
    row = cur.fetchone()
    return row["job_id"] if row else None


def dedupe(run_id: str, settings: Settings) -> dict[str, int]:
    """NEW jobs -> DUPLICATE (same company + title as a job already in the pipeline) or TO_FETCH.

    Same job id: already handled by the primary key (a job id seen in an earlier run or twice
    in this run is never NEW twice). Here: same role under a different job id.
    """
    counts = {"duplicates": 0, "to_fetch": 0}
    with connect(settings.db_url) as conn, conn.cursor() as cur:
        runs.start_run(cur, run_id)
        cur.execute(
            """SELECT job_id, email_title, email_company FROM core.jobs
                WHERE status = 'NEW' ORDER BY first_seen_at, job_id FOR UPDATE"""
        )
        for job in cur.fetchall():
            key = dedupe_key(job["email_company"], job["email_title"])
            original = _find_original(cur, key, job["job_id"], _CANONICAL_STATUSES) if key else None
            if original:
                _set_status(
                    cur,
                    job["job_id"],
                    run_id,
                    "DUPLICATE",
                    reason="same company + title (email)",
                    duplicate_of=original,
                    dedupe_key=key,
                )
                counts["duplicates"] += 1
            else:
                _set_status(cur, job["job_id"], run_id, "TO_FETCH", dedupe_key=key)
                counts["to_fetch"] += 1
        runs.refresh_counters(cur, run_id, settings.score_threshold)
        runs.mark_task_done(cur, run_id, "dedupe")
    log.info("Dedupe: %s", counts)
    return counts


# --------------------------------------------------------------------------------------
# 4. fetch_job_pages
# --------------------------------------------------------------------------------------


def fetch_job_pages(run_id: str, settings: Settings) -> dict[str, Any]:
    """Fetch pages for TO_FETCH jobs, and retry fetch/validate errors up to N attempts.

    Commits after every job, so if the task fails half-way (network), the Airflow retry
    continues with the jobs that are left.
    """
    source = get_page_source(
        settings.pages_source,
        settings.pages_dir,
        settings.fetch_pause_seconds,
        settings.fetch_timeout_seconds,
    )
    fetched = failed = 0
    blocked = None
    with connect(settings.db_url) as conn:
        with conn.cursor() as cur:
            runs.start_run(cur, run_id)
            cur.execute(
                """SELECT job_id FROM core.jobs
                    WHERE status = 'TO_FETCH'
                       OR (status = 'ERROR' AND error_stage IN ('fetch', 'validate')
                           AND fetch_attempts < %s)
                    ORDER BY first_seen_at, job_id LIMIT %s""",
                (settings.max_fetch_attempts, settings.max_fetch_per_run),
            )
            job_ids = [row["job_id"] for row in cur.fetchall()]
        conn.commit()

        for job_id in job_ids:
            try:
                result = source.fetch(job_id)
            except FetchBlocked as exc:
                blocked = str(exc)
                log.warning("Stopping fetch for this run: %s", exc)
                break
            sha = hashlib.sha256(result.content.encode("utf-8")).hexdigest()
            with conn.cursor() as cur:
                cur.execute(
                    """INSERT INTO raw.job_pages
                           (job_id, url, http_status, content, content_sha256, run_id)
                       VALUES (%s, %s, %s, %s, %s, %s)
                       ON CONFLICT (job_id, content_sha256)
                       DO UPDATE SET last_fetched_at = now(), http_status = EXCLUDED.http_status
                       RETURNING id""",
                    (job_id, result.url, result.http_status, result.content, sha, run_id),
                )
                page_id = cur.fetchone()["id"]
                common = {
                    "last_fetch_run_id": run_id,
                    "last_http_status": result.http_status,
                    "last_page_id": page_id,
                }
                cur.execute(
                    "UPDATE core.jobs SET fetch_attempts = fetch_attempts + 1 WHERE job_id = %s",
                    (job_id,),
                )
                if result.http_status == 200:
                    _set_status(cur, job_id, run_id, "FETCHED", **common)
                    fetched += 1
                else:
                    _set_status(
                        cur,
                        job_id,
                        run_id,
                        "ERROR",
                        reason=f"http_{result.http_status}",
                        error_stage="fetch",
                        **common,
                    )
                    failed += 1
            conn.commit()

        with conn.cursor() as cur:
            if blocked:
                runs.merge_details(cur, run_id, {"fetch_blocked": blocked})
            runs.refresh_counters(cur, run_id, settings.score_threshold)
            runs.mark_task_done(cur, run_id, "fetch_job_pages")
    log.info("Pages fetched: %d, failed: %d, blocked: %s", fetched, failed, blocked)
    return {"fetched": fetched, "failed": failed, "blocked": bool(blocked)}


# --------------------------------------------------------------------------------------
# 5. validate
# --------------------------------------------------------------------------------------


def validate(run_id: str, settings: Settings) -> dict[str, int]:
    counts = {"valid": 0, "error": 0, "duplicate": 0}
    with connect(settings.db_url) as conn, conn.cursor() as cur:
        runs.start_run(cur, run_id)
        cur.execute(
            """SELECT j.job_id, j.email_title, j.email_company, j.email_location, p.content
                 FROM core.jobs j JOIN raw.job_pages p ON p.id = j.last_page_id
                WHERE j.status = 'FETCHED' ORDER BY j.first_seen_at, j.job_id FOR UPDATE OF j"""
        )
        for job in cur.fetchall():
            page = parse_job_page(job["content"])
            result = validate_page(
                page, job["email_title"], job["email_company"], settings.min_description_chars
            )
            if not result.ok:
                _set_status(
                    cur,
                    job["job_id"],
                    run_id,
                    "ERROR",
                    reason=result.reason,
                    error_stage="validate",
                )
                counts["error"] += 1
                continue

            key = dedupe_key(result.company, result.title)
            original = (
                _find_original(cur, key, job["job_id"], _CANONICAL_AFTER_FETCH) if key else None
            )
            location = page.location or job["email_location"]
            fields = {
                "title": result.title,
                "company": result.company,
                "location": location,
                # The email often has the "(Hybrid)" / "(Remote)" tag that the page lacks.
                "work_model": detect_work_model(
                    f"{page.location} {job['email_location'] or ''}", page.description
                ),
                "seniority_level": page.seniority_level or None,
                "employment_type": page.employment_type or None,
                "description": page.description,
                "is_closed": page.is_closed,
                "page_dedupe_key": key,
            }
            if original:
                _set_status(
                    cur,
                    job["job_id"],
                    run_id,
                    "DUPLICATE",
                    reason="same company + title (page)",
                    duplicate_of=original,
                    **fields,
                )
                counts["duplicate"] += 1
            else:
                _set_status(cur, job["job_id"], run_id, "VALID", **fields)
                counts["valid"] += 1
        runs.refresh_counters(cur, run_id, settings.score_threshold)
        runs.mark_task_done(cur, run_id, "validate")
    log.info("Validate: %s", counts)
    return counts


# --------------------------------------------------------------------------------------
# 6. prefilter
# --------------------------------------------------------------------------------------


def prefilter(run_id: str, settings: Settings) -> dict[str, int]:
    rules = load_rules(settings.prefilter_rules_path)
    counts = {"queued": 0, "discarded": 0}
    with connect(settings.db_url) as conn, conn.cursor() as cur:
        runs.start_run(cur, run_id)
        cur.execute(
            """SELECT job_id, title, seniority_level, description, is_closed FROM core.jobs
                WHERE status = 'VALID' ORDER BY first_seen_at, job_id FOR UPDATE"""
        )
        for job in cur.fetchall():
            result = apply_prefilter(
                rules,
                title=job["title"],
                seniority_level=job["seniority_level"] or "",
                description=job["description"] or "",
                is_closed=bool(job["is_closed"]),
            )
            if result.passed:
                _set_status(
                    cur, job["job_id"], run_id, "QUEUED", prefilter_rules_version=rules.version
                )
                counts["queued"] += 1
            else:
                _set_status(
                    cur,
                    job["job_id"],
                    run_id,
                    "DISCARDED",
                    reason=result.reason,
                    prefilter_rules_version=rules.version,
                )
                counts["discarded"] += 1
        runs.refresh_counters(cur, run_id, settings.score_threshold)
        runs.mark_task_done(cur, run_id, "prefilter")
    log.info("Prefilter (rules v%s): %s", rules.version, counts)
    return counts


# --------------------------------------------------------------------------------------
# 7-8. score_with_claude, notify (phase 2 and 3)
# --------------------------------------------------------------------------------------


def score_with_claude(run_id: str, settings: Settings) -> dict[str, Any]:
    """Phase 2. For now it leaves QUEUED jobs untouched, so they are scored once it exists."""
    with connect(settings.db_url) as conn, conn.cursor() as cur:
        runs.start_run(cur, run_id)
        cur.execute("SELECT count(*) AS n FROM core.jobs WHERE status = 'QUEUED'")
        queued = cur.fetchone()["n"]
        runs.merge_details(cur, run_id, {"score_with_claude": "not implemented yet (phase 2)"})
        runs.mark_task_done(cur, run_id, "score_with_claude")
    log.info("score_with_claude not implemented yet; %d jobs stay QUEUED", queued)
    return {"queued": queued, "evaluated": 0}


def notify(run_id: str, settings: Settings) -> dict[str, Any]:
    """Phase 3."""
    with connect(settings.db_url) as conn, conn.cursor() as cur:
        runs.start_run(cur, run_id)
        runs.merge_details(cur, run_id, {"notify": "not implemented yet (phase 3)"})
        runs.mark_task_done(cur, run_id, "notify")
    return {"notified": 0}


# --------------------------------------------------------------------------------------
# 9. report
# --------------------------------------------------------------------------------------


def report(run_id: str, settings: Settings) -> dict[str, Any]:
    """Final counters. Runs even if an upstream task failed (trigger rule ALL_DONE)."""
    with connect(settings.db_url) as conn, conn.cursor() as cur:
        runs.start_run(cur, run_id)
        counters = runs.refresh_counters(cur, run_id, settings.score_threshold)
        cur.execute("SELECT details FROM ops.pipeline_runs WHERE run_id = %s", (run_id,))
        completed = set(cur.fetchone()["details"].get("completed_tasks", []))
        missing = [t for t in runs.PIPELINE_TASKS if t not in completed]
        status = "success" if not missing else "partial"
        runs.set_fields(cur, run_id, status=status, finished_at=datetime.now(UTC))
        if missing:
            runs.merge_details(cur, run_id, {"missing_tasks": missing})
    counters.update(status=status, missing_tasks=missing)
    log.info("Run %s: %s", run_id, counters)
    return counters
