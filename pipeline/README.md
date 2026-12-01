# v2 pipeline: Python + Apache Airflow + PostgreSQL

> **Work in progress (branch `v2-airflow`).** Phase 1 of 4 is done: infrastructure, database,
> DAG, and every step up to the pre-filter. Scoring with Claude (phase 2) and Gmail +
> email notification (phase 3) are placeholders that leave jobs `QUEUED`. The full
> write-up comes in phase 4. Nothing in this folder reports results from real job alerts yet.

Rebuild of the v1 n8n workflow (see the [main README](../README.md#production-run-1926-nov-2026))
as a data pipeline that fixes the problems found in the 19–26 Nov 2026 run.

## Run it

Requires Docker with Compose v2. No credentials needed for the demo.

```bash
docker compose up -d --build        # from the repository root; first build takes a few minutes
docker compose ps                   # wait until airflow-apiserver is "healthy"
```

- Airflow UI: <http://localhost:8080> (local only, no login). The DAG `job_screening` starts
  paused: unpause it and press ▶ *Trigger*, or run
  `docker compose exec airflow-scheduler airflow dags trigger job_screening`.
- PostgreSQL: `localhost:5433`, database `jobs`, user `jobs`, password `jobs` unless set in `.env`.

```bash
docker compose exec postgres psql -U jobs -d jobs -c "SELECT job_id, status, status_reason FROM core.jobs ORDER BY job_id;"
docker compose exec postgres psql -U jobs -d jobs -c "SELECT * FROM ops.pipeline_runs ORDER BY started_at;"
docker compose run --rm tests       # test suite inside the image, against this PostgreSQL
docker compose down                 # stop (keeps data);  down -v  also deletes the data
```

## Layout

```text
pipeline/
├── dags/job_screening.py   the DAG: 9 small tasks, each a call into jobpipe.tasks
├── jobpipe/                the code (importable and testable without Airflow)
│   ├── tasks.py            one function per task; state lives in PostgreSQL, not XCom
│   ├── sources.py          alert sources: .eml folder (now) and Gmail API (phase 3)
│   ├── extract.py          job ids, titles, companies from alert emails
│   ├── normalize.py        title/company normalisation and the dedupe key
│   ├── pages.py            job page fetch (local folder or public page) and parsing
│   ├── validate.py         no title / no description -> ERROR, never sent to Claude
│   ├── prefilter.py        versioned regex rules (rules/prefilter_vN.yaml)
│   ├── runs.py             per-run counters in ops.pipeline_runs
│   └── migrate.py          applies migrations/*.sql in order, with checksums
├── migrations/             001 schemas, 002 raw, 003 core, 004 ops
├── rules/                  prefilter_v1.yaml (exact port of v1), prefilter_v2.yaml (+ closed postings)
├── sample_data/            synthetic alert emails and job pages (see its README)
└── tests/                  pytest
```
