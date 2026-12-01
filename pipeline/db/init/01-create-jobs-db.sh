#!/bin/bash
# Runs once, when the PostgreSQL volume is created (docker-entrypoint-initdb.d).
# Creates a separate database and role for the pipeline data, so the Airflow metadata
# database and the job data don't share an owner (and Power BI can connect to `jobs` only).
set -euo pipefail

psql -v ON_ERROR_STOP=1 -v jobs_password="${JOBS_DB_PASSWORD}" \
     --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'EOSQL'
CREATE ROLE jobs LOGIN PASSWORD :'jobs_password';
CREATE DATABASE jobs OWNER jobs;
EOSQL
