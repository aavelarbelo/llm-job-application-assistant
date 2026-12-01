"""Fetch and parse public job pages.

Two sources, chosen with JOB_PAGES_SOURCE:
  - "local":    reads <job_id>.html from a folder (tests and demo; no network).
  - "linkedin": GET https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/<job_id>, the same
                public endpoint v1 used.

Terms of use (same notice as v1): reading public LinkedIn pages without the official API may
conflict with LinkedIn's terms. This is for personal, low-volume use only: one request at a
time, a pause between requests (FETCH_PAUSE_SECONDS, default 3 s) and a cap per run
(MAX_FETCH_PER_RUN). If LinkedIn answers 429 or 999 (rate limit / blocked), fetching stops
for the rest of the run. There is no retry, proxy rotation or other way around the block.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from bs4 import BeautifulSoup

LINKEDIN_JOB_URL = "https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{job_id}"
USER_AGENT = "llm-job-application-assistant/2 (personal, low-volume job screening)"
BLOCKED_STATUSES = {429, 999}
_CLOSED_RE = re.compile(r"no longer accepting applications|já não aceita candidaturas", re.I)


class FetchBlocked(Exception):
    """The site rate-limited or blocked us. Stop fetching for this run; do not retry."""


@dataclass(frozen=True)
class FetchResult:
    job_id: str
    url: str
    http_status: int | None
    content: str


class LocalPageSource:
    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.pause_seconds = 0.0

    def fetch(self, job_id: str) -> FetchResult:
        path = self.folder / f"{job_id}.html"
        if not path.exists():
            return FetchResult(job_id, path.as_uri(), 404, "")
        return FetchResult(job_id, path.as_uri(), 200, path.read_text(encoding="utf-8"))


class LinkedInPageSource:
    def __init__(self, pause_seconds: float, timeout_seconds: float):
        self.pause_seconds = pause_seconds
        self.timeout_seconds = timeout_seconds
        self._last_request = 0.0

    def fetch(self, job_id: str) -> FetchResult:
        import requests  # imported here so local mode and tests don't need it

        wait = self.pause_seconds - (time.monotonic() - self._last_request)
        if wait > 0:
            time.sleep(wait)
        url = LINKEDIN_JOB_URL.format(job_id=job_id)
        try:
            resp = requests.get(
                url, headers={"User-Agent": USER_AGENT}, timeout=self.timeout_seconds
            )
        finally:
            self._last_request = time.monotonic()
        if resp.status_code in BLOCKED_STATUSES:
            raise FetchBlocked(f"HTTP {resp.status_code} for job {job_id}")
        # 5xx: let the exception reach Airflow, which retries the task with backoff.
        if resp.status_code >= 500:
            resp.raise_for_status()
        return FetchResult(job_id, url, resp.status_code, resp.text if resp.ok else "")


def get_page_source(
    source: str, pages_dir: Path, pause_seconds: float, timeout_seconds: float
) -> LocalPageSource | LinkedInPageSource:
    if source == "local":
        return LocalPageSource(pages_dir)
    if source == "linkedin":
        return LinkedInPageSource(pause_seconds, timeout_seconds)
    raise ValueError(f"Unknown JOB_PAGES_SOURCE {source!r}: use 'local' or 'linkedin'.")


# --------------------------------------------------------------------------------------
# Parsing (same selectors as v1's "Preparar prompt" node)
# --------------------------------------------------------------------------------------


@dataclass
class ParsedPage:
    title: str = ""
    company: str = ""
    location: str = ""
    description: str = ""
    criteria: dict[str, str] = field(default_factory=dict)
    is_closed: bool = False

    @property
    def seniority_level(self) -> str:
        return self.criteria.get("Seniority level", "")

    @property
    def employment_type(self) -> str:
        return self.criteria.get("Employment type", "")


def _text(node) -> str:
    if node is None:
        return ""
    return re.sub(r"[ \t]+", " ", node.get_text(" ")).strip()


def _multiline_text(node) -> str:
    """Text with line breaks at block elements, blank lines collapsed."""
    if node is None:
        return ""
    for br in node.find_all("br"):
        br.replace_with("\n")
    for block in node.find_all(["p", "li", "div", "h1", "h2", "h3", "h4", "ul", "ol"]):
        block.insert_after("\n")
    text = node.get_text("")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n")]
    return "\n".join(line for line in lines if line)


def parse_job_page(html: str) -> ParsedPage:
    if not html or not html.strip():
        return ParsedPage()
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style"]):
        tag.decompose()

    page = ParsedPage(
        title=_text(soup.select_one(".top-card-layout__title, .topcard__title")),
        company=_text(soup.select_one(".topcard__org-name-link, .topcard__org-name")),
        location=_text(soup.select_one(".topcard__flavor--bullet")),
    )
    # Only the block written by the recruiter; the whole description section as a fallback.
    # (Not one comma selector: select_one would return whichever comes first in the page.)
    block = soup.select_one(".show-more-less-html__markup")
    if block is None:
        block = soup.select_one(".description__text")
    page.description = _multiline_text(block)
    for item in soup.select(".description__job-criteria-item"):
        key = _text(item.select_one(".description__job-criteria-subheader"))
        value = _text(item.select_one(".description__job-criteria-text"))
        if key:
            page.criteria[key] = value
    closed = soup.select_one(".closed-job")
    page.is_closed = bool(closed) or bool(
        _CLOSED_RE.search(_text(soup.select_one(".top-card-layout")))
    )
    return page


_WORK_MODEL_TAGS = (
    ("hybrid", re.compile(r"\bhybrid\b|\bh[ií]brido\b", re.I)),
    ("remote", re.compile(r"\bremote\b|\bremoto\b|\bteletrabalho\b", re.I)),
    ("on_site", re.compile(r"\bon[- ]?site\b|\bpresencial\b", re.I)),
)


def detect_work_model(location: str, description: str) -> str:
    """remote / hybrid / on_site / unknown.

    The tag next to the location ("Porto (Hybrid)") wins. Otherwise the description is
    searched, hybrid first, because hybrid postings usually also mention "remote".
    """
    for text in (location, description):
        for name, pattern in _WORK_MODEL_TAGS:
            if text and pattern.search(text):
                return name
    return "unknown"
