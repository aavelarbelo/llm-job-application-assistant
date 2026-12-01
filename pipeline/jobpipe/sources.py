"""Where alert emails come from. Both sources return the raw MIME bytes, untouched.

- EmlSource: a local folder of .eml files (tests, demo, or emails exported by hand).
- GmailSource: the Gmail API with a read-only scope (implemented in phase 3).

Neither source marks, moves or deletes anything: idempotency comes from the Message-ID
being unique in raw.alert_emails, not from changing the mailbox.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime
from email import policy
from email.parser import BytesParser
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class RawAlert:
    message_id: str
    source: str  # "eml" | "gmail"
    source_ref: str  # file name or Gmail id
    subject: str | None
    sent_at: datetime | None
    raw_message: bytes

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.raw_message).hexdigest()


class AlertSource(Protocol):
    def read(self) -> list[RawAlert]: ...


def raw_alert_from_bytes(data: bytes, source: str, source_ref: str) -> RawAlert:
    """Read the headers we index on. The body is parsed later, in extract."""
    msg = BytesParser(policy=policy.default).parsebytes(data, headersonly=True)
    message_id = (msg.get("Message-ID") or "").strip()
    if not message_id:
        # No Message-ID (rare, e.g. a hand-made file): fall back to the content hash,
        # which is still stable across runs.
        message_id = "sha256:" + hashlib.sha256(data).hexdigest()
    sent_at = None
    if msg.get("Date"):
        try:
            sent_at = parsedate_to_datetime(str(msg["Date"]))
        except (TypeError, ValueError):
            sent_at = None
    subject = str(msg["Subject"]) if msg.get("Subject") else None
    return RawAlert(message_id, source, source_ref, subject, sent_at, data)


class EmlSource:
    def __init__(self, folder: Path):
        self.folder = Path(folder)

    def read(self) -> list[RawAlert]:
        if not self.folder.is_dir():
            raise FileNotFoundError(f"Alert folder not found: {self.folder}")
        return [
            raw_alert_from_bytes(path.read_bytes(), "eml", path.name)
            for path in sorted(self.folder.glob("*.eml"))
        ]


class GmailSource:
    """Gmail API, read-only. Implemented in phase 3 (needs OAuth credentials)."""

    def __init__(self, label: str):
        self.label = label

    def read(self) -> list[RawAlert]:
        raise NotImplementedError(
            "INGEST_MODE=gmail is not implemented yet (phase 3). Use INGEST_MODE=eml."
        )


def get_source(mode: str, eml_dir: Path, gmail_label: str) -> AlertSource:
    if mode == "eml":
        return EmlSource(eml_dir)
    if mode == "gmail":
        return GmailSource(gmail_label)
    raise ValueError(f"Unknown INGEST_MODE {mode!r}: use 'eml' or 'gmail'.")
