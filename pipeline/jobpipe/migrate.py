"""Apply the versioned SQL migrations in pipeline/migrations, in file-name order.

Applied files are recorded in ops.schema_migrations with a checksum. A migration that was
already applied is skipped; if its file has changed since, the run fails instead of silently
diverging (write a new migration instead of editing an old one).

Usage:  python -m jobpipe.migrate
"""

from __future__ import annotations

import hashlib
import logging
import sys
from pathlib import Path

from jobpipe.config import PIPELINE_DIR, Settings
from jobpipe.db import connect

log = logging.getLogger(__name__)

MIGRATIONS_DIR = PIPELINE_DIR / "migrations"
_LOCK_ID = 7_400_201  # arbitrary constant for pg_advisory_xact_lock


def migrate(db_url: str, migrations_dir: Path = MIGRATIONS_DIR) -> list[str]:
    """Apply pending migrations. Returns the names of the files applied in this call."""
    files = sorted(migrations_dir.glob("*.sql"))
    applied_now: list[str] = []
    with connect(db_url) as conn, conn.cursor() as cur:
        # Only one migrator at a time (airflow-init and tests could overlap).
        cur.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK_ID,))
        cur.execute("CREATE SCHEMA IF NOT EXISTS ops")
        cur.execute(
            """CREATE TABLE IF NOT EXISTS ops.schema_migrations (
                   version    TEXT PRIMARY KEY,
                   checksum   TEXT NOT NULL,
                   applied_at TIMESTAMPTZ NOT NULL DEFAULT now())"""
        )
        cur.execute("SELECT version, checksum FROM ops.schema_migrations")
        done = {row["version"]: row["checksum"] for row in cur.fetchall()}

        for path in files:
            sql = path.read_text(encoding="utf-8")
            checksum = hashlib.sha256(sql.encode("utf-8")).hexdigest()
            if path.name in done:
                if done[path.name] != checksum:
                    raise RuntimeError(
                        f"Migration {path.name} was changed after being applied. "
                        "Add a new migration file instead of editing an applied one."
                    )
                continue
            log.info("Applying migration %s", path.name)
            cur.execute(sql)
            cur.execute(
                "INSERT INTO ops.schema_migrations (version, checksum) VALUES (%s, %s)",
                (path.name, checksum),
            )
            applied_now.append(path.name)
    return applied_now


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    applied = migrate(Settings.from_env().db_url)
    print(f"Migrations applied: {applied or 'none (database is up to date)'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
