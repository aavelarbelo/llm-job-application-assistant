"""Settings, read from environment variables only.

No secret has a default value here. Local, non-secret defaults (paths, limits) do, so the
pipeline runs in .eml demo mode without any configuration.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PIPELINE_DIR = Path(__file__).resolve().parent.parent


def _int(name: str, default: int) -> int:
    value = os.environ.get(name, "").strip()
    return int(value) if value else default


def _float(name: str, default: float) -> float:
    value = os.environ.get(name, "").strip()
    return float(value) if value else default


@dataclass(frozen=True)
class Settings:
    # Database for pipeline data (not the Airflow metadata database).
    db_url: str

    # Ingestion: "eml" (local folder of .eml files) or "gmail" (Gmail API, read-only).
    ingest_mode: str
    alerts_eml_dir: Path
    gmail_label: str

    # Job pages: "local" (folder of <job_id>.html files) or "linkedin" (public job page).
    pages_source: str
    pages_dir: Path
    fetch_pause_seconds: float
    fetch_timeout_seconds: float
    max_fetch_per_run: int
    max_fetch_attempts: int

    # Validation and pre-filter.
    min_description_chars: int
    prefilter_rules_path: Path

    # Scoring.
    max_evaluations_per_run: int
    score_threshold: int

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            db_url=os.environ.get("JOBS_DB_URL", "postgresql://jobs:jobs@localhost:5432/jobs"),
            ingest_mode=os.environ.get("INGEST_MODE", "eml").strip().lower(),
            alerts_eml_dir=Path(
                os.environ.get("ALERTS_EML_DIR", PIPELINE_DIR / "sample_data" / "alerts")
            ),
            gmail_label=os.environ.get("GMAIL_LABEL", "vagas-linkedin"),
            pages_source=os.environ.get("JOB_PAGES_SOURCE", "local").strip().lower(),
            pages_dir=Path(os.environ.get("JOB_PAGES_DIR", PIPELINE_DIR / "sample_data" / "pages")),
            fetch_pause_seconds=_float("FETCH_PAUSE_SECONDS", 3.0),
            fetch_timeout_seconds=_float("FETCH_TIMEOUT_SECONDS", 20.0),
            max_fetch_per_run=_int("MAX_FETCH_PER_RUN", 30),
            max_fetch_attempts=_int("MAX_FETCH_ATTEMPTS", 3),
            min_description_chars=_int("MIN_DESCRIPTION_CHARS", 200),
            prefilter_rules_path=Path(
                os.environ.get("PREFILTER_RULES_PATH", PIPELINE_DIR / "rules" / "prefilter_v2.yaml")
            ),
            max_evaluations_per_run=_int("MAX_EVALUATIONS_PER_RUN", 15),
            score_threshold=_int("SCORE_THRESHOLD", 60),
        )
