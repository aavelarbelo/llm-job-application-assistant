"""Shared fixtures.

Database tests need a PostgreSQL server. They use TEST_DATABASE_URL (a server where the user
may create databases), create a fresh `jobpipe_test` database once per session and empty the
tables before each test. Without a reachable server those tests are skipped, not failed;
CI always provides one.
"""

from __future__ import annotations

import os
from dataclasses import replace
from urllib.parse import urlparse, urlunparse

import psycopg2
import psycopg2.extras
import pytest

from jobpipe.config import PIPELINE_DIR, Settings
from jobpipe.migrate import migrate

SAMPLE_DIR = PIPELINE_DIR / "sample_data"
TEST_DB_NAME = "jobpipe_test"


@pytest.fixture(scope="session")
def admin_url() -> str:
    return os.environ.get("TEST_DATABASE_URL", "postgresql://postgres@127.0.0.1:5432/postgres")


@pytest.fixture(scope="session")
def db_url(admin_url: str) -> str:
    try:
        conn = psycopg2.connect(admin_url, connect_timeout=3)
    except psycopg2.OperationalError as exc:
        pytest.skip(f"PostgreSQL not reachable at TEST_DATABASE_URL ({exc.__class__.__name__})")
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute(f"DROP DATABASE IF EXISTS {TEST_DB_NAME} WITH (FORCE)")
        cur.execute(f"CREATE DATABASE {TEST_DB_NAME}")
    conn.close()
    url = urlunparse(urlparse(admin_url)._replace(path=f"/{TEST_DB_NAME}"))
    migrate(url)
    return url


@pytest.fixture
def clean_db(db_url: str) -> str:
    conn = psycopg2.connect(db_url)
    with conn, conn.cursor() as cur:
        cur.execute(
            """TRUNCATE core.evaluations, raw.llm_responses, core.job_sightings, core.jobs,
                        raw.job_pages, raw.alert_emails, ops.pipeline_runs
               RESTART IDENTITY CASCADE"""
        )
    conn.close()
    return db_url


@pytest.fixture
def settings(clean_db: str) -> Settings:
    """Settings for the sample data, local pages, no network."""
    base = Settings.from_env()
    return replace(
        base,
        db_url=clean_db,
        ingest_mode="eml",
        alerts_eml_dir=SAMPLE_DIR / "alerts",
        pages_source="local",
        pages_dir=SAMPLE_DIR / "pages",
        min_description_chars=200,
        max_fetch_attempts=3,
        max_fetch_per_run=30,
        prefilter_rules_path=PIPELINE_DIR / "rules" / "prefilter_v2.yaml",
    )


@pytest.fixture
def query(clean_db: str):
    """query(sql, params) -> list of dict rows, on the test database."""

    def _query(sql: str, params: tuple = ()) -> list[dict]:
        conn = psycopg2.connect(clean_db, cursor_factory=psycopg2.extras.RealDictCursor)
        try:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                return [dict(r) for r in cur.fetchall()]
        finally:
            conn.close()

    return _query
