"""End-to-end tests of the tasks against PostgreSQL, using the sample data.

Sample data (pipeline/sample_data, all synthetic):
  alert A: 4000000001 Junior Data Engineer, 0002 Senior Data Engineer, 0003 Data Analyst
           Intern, 0004 Junior BI Developer (blank page)
  alert B: 0001 again, 0005 same role as 0001 under another id ("(m/f/d)", "Lda."),
           0006 asks for 3+ years, 0007 closed, 0008 Mid-Senior level,
           0009 card with no text whose page is the same role as 0003
"""

from __future__ import annotations

import shutil
from dataclasses import replace

import pytest

from jobpipe import tasks
from jobpipe.migrate import migrate
from jobpipe.runs import PIPELINE_TASKS

STEPS = [getattr(tasks, name) for name in PIPELINE_TASKS] + [tasks.report]

EXPECTED_STATUS = {
    "4000000001": ("QUEUED", None),
    "4000000002": ("DISCARDED", "title: Senior Data Engineer"),
    "4000000003": ("QUEUED", None),
    "4000000004": ("ERROR", "missing_description"),
    "4000000005": ("DUPLICATE", "same company + title (email)"),
    "4000000006": ("DISCARDED", "years: 3+ years"),
    "4000000007": ("DISCARDED", "closed"),
    "4000000008": ("DISCARDED", "level: Mid-Senior level"),
    "4000000009": ("DUPLICATE", "same company + title (page)"),
}

TABLES = [
    "raw.alert_emails",
    "raw.job_pages",
    "raw.llm_responses",
    "core.jobs",
    "core.job_sightings",
    "core.evaluations",
]


def run_pipeline(run_id, settings):
    return [step(run_id, settings) for step in STEPS][-1]


def row_counts(query):
    return {t: query(f"SELECT count(*) AS n FROM {t}")[0]["n"] for t in TABLES}


def test_first_run_statuses_and_counters(settings, query):
    report = run_pipeline("run-1", settings)

    jobs = {
        r["job_id"]: (r["status"], r["status_reason"])
        for r in query("SELECT job_id, status, status_reason FROM core.jobs")
    }
    assert jobs == EXPECTED_STATUS

    dupes = {
        r["job_id"]: r["duplicate_of"]
        for r in query("SELECT job_id, duplicate_of FROM core.jobs WHERE status = 'DUPLICATE'")
    }
    assert dupes == {"4000000005": "4000000001", "4000000009": "4000000003"}

    run = query("SELECT * FROM ops.pipeline_runs WHERE run_id = 'run-1'")[0]
    assert run["status"] == "success" and run["finished_at"] is not None
    assert (run["alerts_read"], run["alerts_new"], run["jobs_extracted"]) == (2, 2, 10)
    # 1 job id repeated in the run + 0005 (email) + 0009 (page)
    assert run["duplicates_removed"] == 3
    assert run["details"]["duplicates"] == {
        "repeated_in_run": 1,
        "seen_in_previous_runs": 0,
        "same_company_title": 2,
    }
    assert run["pages_fetched"] == 8  # 9 distinct ids - 0005, skipped before fetching
    assert (run["discarded_prefilter"], run["errors"], run["queued_backlog"]) == (4, 1, 2)
    assert (run["evaluated"], run["score_ge_60"], run["notified"]) == (0, 0, 0)
    assert run["prefilter_rules_version"] == "2"
    assert report["status"] == "success"


def test_enriched_columns_for_power_bi(settings, query):
    run_pipeline("run-1", settings)
    row = query("SELECT * FROM core.jobs WHERE job_id = '4000000001'")[0]
    assert row["title"] == "Junior Data Engineer"
    assert row["company"] == "Northwind Analytics"
    assert row["location"] == "Porto, Porto, Portugal"
    assert row["work_model"] == "hybrid"
    assert row["seniority_level"] == "Entry level"
    assert row["link"] == "https://www.linkedin.com/jobs/view/4000000001/"
    remote = query("SELECT work_model FROM core.jobs WHERE job_id = '4000000006'")[0]
    assert remote["work_model"] == "remote"  # from the "(Remote)" tag in the email


def test_raw_data_is_kept(settings, query):
    run_pipeline("run-1", settings)
    emails = query("SELECT message_id, raw_message, content_sha256 FROM raw.alert_emails")
    assert {e["message_id"] for e in emails} == {
        "<sample-alert-a@example.invalid>",
        "<sample-alert-b@example.invalid>",
    }
    assert all(bytes(e["raw_message"]).startswith(b"From:") for e in emails)
    blank = query("SELECT content, http_status FROM raw.job_pages WHERE job_id = '4000000004'")
    assert blank[0]["http_status"] == 200 and "Tailspin Retail" in blank[0]["content"]


def test_running_twice_does_not_duplicate_anything(settings, query):
    run_pipeline("run-1", settings)
    after_first = row_counts(query)
    statuses_first = query("SELECT job_id, status, status_reason FROM core.jobs ORDER BY 1")

    run_pipeline("run-2", settings)
    assert row_counts(query) == after_first
    assert query("SELECT job_id, status, status_reason FROM core.jobs ORDER BY 1") == statuses_first

    run2 = query("SELECT * FROM ops.pipeline_runs WHERE run_id = 'run-2'")[0]
    assert (run2["alerts_read"], run2["alerts_new"], run2["jobs_extracted"]) == (2, 0, 0)
    assert run2["duplicates_removed"] == 0
    assert run2["discarded_prefilter"] == 0
    # The blank page is retried (attempt 2 of 3) and fails again: visible, not duplicated.
    assert (run2["pages_fetched"], run2["errors"]) == (1, 1)


def test_rerunning_tasks_within_the_same_run_is_safe(settings, query):
    run_pipeline("run-1", settings)
    counters_before = query("SELECT * FROM ops.pipeline_runs WHERE run_id = 'run-1'")[0]
    counts_before = row_counts(query)
    # Airflow "clear task" re-runs a task with the same run_id.
    for step in STEPS[:2]:
        step("run-1", settings)
    tasks.report("run-1", settings)
    counters_after = query("SELECT * FROM ops.pipeline_runs WHERE run_id = 'run-1'")[0]
    assert row_counts(query) == counts_before
    for col in (
        "alerts_read",
        "alerts_new",
        "jobs_extracted",
        "duplicates_removed",
        "pages_fetched",
        "discarded_prefilter",
        "errors",
    ):
        assert counters_after[col] == counters_before[col], col


def test_blank_page_retries_stop_after_max_attempts(settings, query):
    for i in range(1, 6):
        run_pipeline(f"run-{i}", settings)
    row = query("SELECT status, fetch_attempts FROM core.jobs WHERE job_id = '4000000004'")[0]
    assert row == {"status": "ERROR", "fetch_attempts": 3}
    last = query("SELECT pages_fetched, errors FROM ops.pipeline_runs WHERE run_id = 'run-5'")[0]
    assert last == {"pages_fetched": 0, "errors": 0}


def test_new_email_with_known_job_id_is_counted_as_seen_before(settings, query, tmp_path):
    run_pipeline("run-1", settings)
    # A later alert that repeats job 0001 (copy of alert A with a new Message-ID).
    alerts_dir = tmp_path / "alerts"
    shutil.copytree(settings.alerts_eml_dir, alerts_dir)
    data = (alerts_dir / "2026-12-01_alert-a.eml").read_bytes()
    (alerts_dir / "2026-12-02_alert-c.eml").write_bytes(
        data.replace(b"<sample-alert-a@example.invalid>", b"<sample-alert-c@example.invalid>")
    )
    settings2 = replace(settings, alerts_eml_dir=alerts_dir)

    run_pipeline("run-2", settings2)
    run2 = query("SELECT * FROM ops.pipeline_runs WHERE run_id = 'run-2'")[0]
    assert (run2["alerts_new"], run2["jobs_extracted"]) == (1, 4)
    assert run2["details"]["duplicates"]["seen_in_previous_runs"] == 4
    assert query("SELECT count(*) AS n FROM core.jobs")[0]["n"] == 9


def test_report_marks_run_partial_when_a_task_did_not_finish(settings, query):
    for step in STEPS[:3]:  # ingest, extract, dedupe only
        step("run-x", settings)
    report = tasks.report("run-x", settings)
    assert report["status"] == "partial"
    assert "fetch_job_pages" in report["missing_tasks"]


def test_migrations_are_idempotent_and_protected(db_url, tmp_path):
    assert migrate(db_url) == []  # already applied by the fixture
    # Editing an applied migration must fail loudly.
    from jobpipe.migrate import MIGRATIONS_DIR

    for f in MIGRATIONS_DIR.glob("*.sql"):
        shutil.copy(f, tmp_path / f.name)
    (tmp_path / "001_create_schemas.sql").write_text("-- edited\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="changed after being applied"):
        migrate(db_url, tmp_path)
