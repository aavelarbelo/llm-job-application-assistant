"""The DAG loads and has the expected shape. Skipped where Airflow is not installed."""

import pytest

pytest.importorskip("airflow")

from airflow.dag_processing.dagbag import DagBag  # noqa: E402

from jobpipe.config import PIPELINE_DIR  # noqa: E402

EXPECTED_ORDER = [
    "ingest_alerts",
    "extract_jobs",
    "dedupe",
    "fetch_job_pages",
    "validate",
    "prefilter",
    "score_with_claude",
    "notify",
    "report",
]
NETWORK_TASKS = {"ingest_alerts", "fetch_job_pages", "score_with_claude", "notify"}


@pytest.fixture(scope="module")
def dag():
    bag = DagBag(dag_folder=str(PIPELINE_DIR / "dags"))
    assert bag.import_errors == {}
    return bag.dags["job_screening"]


def test_tasks_form_a_single_chain_in_order(dag):
    assert sorted(dag.task_ids) == sorted(EXPECTED_ORDER)
    for upstream, downstream in zip(EXPECTED_ORDER, EXPECTED_ORDER[1:], strict=False):
        assert dag.get_task(downstream).upstream_task_ids == {upstream}


def test_network_tasks_retry_with_backoff(dag):
    for task_id in NETWORK_TASKS:
        task = dag.get_task(task_id)
        assert task.retries == 3 and task.retry_exponential_backoff, task_id


def test_report_runs_even_after_a_failure(dag):
    assert dag.get_task("report").trigger_rule == "all_done"


def test_schedule_and_concurrency(dag):
    assert dag.max_active_runs == 1
    assert dag.catchup is False
