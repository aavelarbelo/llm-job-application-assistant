"""Daily job-alert screening (v2).

ingest_alerts -> extract_jobs -> dedupe -> fetch_job_pages -> validate -> prefilter
              -> score_with_claude -> notify -> report

Each task is a thin wrapper around a function in jobpipe.tasks. Tasks share no data through
XCom: every task reads its input from PostgreSQL by status, so any task can be cleared and
re-run on its own. Only the network tasks get several retries with exponential backoff.
"""

from __future__ import annotations

from datetime import timedelta

import pendulum
from airflow.sdk import TriggerRule, dag, get_current_context, task

from jobpipe import tasks
from jobpipe.config import Settings

LOCAL_TZ = pendulum.timezone("Europe/Lisbon")

NETWORK_RETRIES = {
    "retries": 3,
    "retry_delay": timedelta(minutes=1),
    "retry_exponential_backoff": True,
    "max_retry_delay": timedelta(minutes=15),
}


def _run(step) -> dict:
    run_id = get_current_context()["run_id"]
    return step(run_id, Settings.from_env())


@dag(
    dag_id="job_screening",
    description="LinkedIn job alerts -> dedupe -> validate -> pre-filter -> Claude -> notify",
    schedule="0 8 * * *",  # 08:00 Portugal time, as v1
    start_date=pendulum.datetime(2026, 12, 1, tz=LOCAL_TZ),
    catchup=False,
    max_active_runs=1,  # runs share state in the database; never two at once
    default_args={"retries": 1, "retry_delay": timedelta(seconds=30)},
    tags=["jobs", "v2"],
)
def job_screening():
    @task(**NETWORK_RETRIES)  # Gmail API in gmail mode
    def ingest_alerts():
        return _run(tasks.ingest_alerts)

    @task
    def extract_jobs():
        return _run(tasks.extract_jobs)

    @task
    def dedupe():
        return _run(tasks.dedupe)

    @task(**NETWORK_RETRIES)
    def fetch_job_pages():
        return _run(tasks.fetch_job_pages)

    @task
    def validate():
        return _run(tasks.validate)

    @task
    def prefilter():
        return _run(tasks.prefilter)

    @task(**NETWORK_RETRIES)
    def score_with_claude():
        return _run(tasks.score_with_claude)

    @task(**NETWORK_RETRIES)
    def notify():
        return _run(tasks.notify)

    @task(trigger_rule=TriggerRule.ALL_DONE)  # record the counters even after a failure
    def report():
        return _run(tasks.report)

    (
        ingest_alerts()
        >> extract_jobs()
        >> dedupe()
        >> fetch_job_pages()
        >> validate()
        >> prefilter()
        >> score_with_claude()
        >> notify()
        >> report()
    )


job_screening()
