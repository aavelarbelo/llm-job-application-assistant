"""Extract job mentions from a LinkedIn job-alert email.

One alert email lists several jobs. v1 only extracted the job ids (regex on
`jobs/view/<id>`); v2 also tries to read the title, company and location shown in the email,
because they are needed to deduplicate *before* fetching any page.

The email layout is not a stable API, so this is best effort:
  - the job id comes from the link (reliable);
  - the title is the text of the first non-empty link to that job;
  - "Company · Location" is the next line of text in the same card.
If the card text can't be read, the job is still extracted with only its id; the job page
(fetched later) is the authoritative source for title and company.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser

from bs4 import BeautifulSoup, Tag

JOB_ID_RE = re.compile(r"/jobs/view/(\d{6,})")
_CARD_PARENTS = ("td", "tr", "table", "div", "li")
_SEPARATORS = re.compile(r"\s+[·•|]\s+")


@dataclass
class JobMention:
    job_id: str
    position: int
    title: str | None = None
    company: str | None = None
    location: str | None = None

    @property
    def link(self) -> str:
        return canonical_link(self.job_id)


def canonical_link(job_id: str) -> str:
    """Public job URL without tracking parameters."""
    return f"https://www.linkedin.com/jobs/view/{job_id}/"


def _bodies(raw_message: bytes) -> tuple[str, str]:
    """Return (html, text) bodies of the email; either may be empty."""
    msg: EmailMessage = BytesParser(policy=policy.default).parsebytes(raw_message)
    html_part = msg.get_body(preferencelist=("html",))
    text_part = msg.get_body(preferencelist=("plain",))
    html = html_part.get_content() if html_part is not None else ""
    text = text_part.get_content() if text_part is not None else ""
    return html, text


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _card_lines(anchor: Tag) -> list[str]:
    """Visible text lines of the smallest block around the link that has more than the title."""
    title = _clean(anchor.get_text(" "))
    for parent in anchor.parents:
        if not isinstance(parent, Tag) or parent.name not in _CARD_PARENTS:
            continue
        lines = [_clean(s) for s in parent.get_text("\n").split("\n")]
        lines = [line for line in lines if line]
        if len(lines) > 1 and title in lines:
            return lines
    return []


def _company_location(lines: list[str], title: str) -> tuple[str | None, str | None]:
    """From the card lines, read 'Company · Location' (the line after the title)."""
    try:
        idx = lines.index(title)
    except ValueError:
        return None, None
    if idx + 1 >= len(lines):
        return None, None
    parts = [p.strip() for p in _SEPARATORS.split(lines[idx + 1], maxsplit=1)]
    company = parts[0] or None
    location = parts[1] if len(parts) > 1 and parts[1] else None
    return company, location


def extract_mentions(raw_message: bytes) -> list[JobMention]:
    """All distinct job ids in the email, in order of first appearance."""
    html, text = _bodies(raw_message)
    mentions: dict[str, JobMention] = {}

    if html:
        soup = BeautifulSoup(html, "lxml")
        for anchor in soup.find_all("a", href=True):
            match = JOB_ID_RE.search(anchor["href"])
            if not match:
                continue
            job_id = match.group(1)
            mention = mentions.setdefault(job_id, JobMention(job_id, len(mentions) + 1))
            title = _clean(anchor.get_text(" "))
            if title and mention.title is None:
                mention.title = title
                mention.company, mention.location = _company_location(_card_lines(anchor), title)

    # Plain text part (or an email with no HTML): pick up any id the HTML did not have.
    for match in JOB_ID_RE.finditer(text):
        job_id = match.group(1)
        mentions.setdefault(job_id, JobMention(job_id, len(mentions) + 1))

    return list(mentions.values())
