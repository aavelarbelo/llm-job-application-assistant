"""Thin PostgreSQL helpers (psycopg2). Each task opens one connection and commits explicitly."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import psycopg2
import psycopg2.extras


@contextmanager
def connect(db_url: str) -> Iterator[psycopg2.extensions.connection]:
    """Open a connection; commit on success, roll back on error, always close."""
    conn = psycopg2.connect(db_url, cursor_factory=psycopg2.extras.RealDictCursor)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
