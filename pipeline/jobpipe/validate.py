"""Validation before any LLM call.

v1 bug: when the job page came back empty, Claude scored an empty description 0 and the job
was logged as a normal low-fit rejection. In v2, a job without a title or without a usable
description goes to ERROR with a reason, and Claude is never called for it.
"""

from __future__ import annotations

from dataclasses import dataclass

from jobpipe.pages import ParsedPage


@dataclass(frozen=True)
class ValidationResult:
    ok: bool
    reason: str | None  # 'missing_title' | 'missing_description' | 'description_too_short'
    title: str
    company: str


def validate_page(
    page: ParsedPage,
    email_title: str | None,
    email_company: str | None,
    min_description_chars: int,
) -> ValidationResult:
    # The page is authoritative; the email is a fallback for title and company only.
    title = page.title or (email_title or "")
    company = page.company or (email_company or "")
    description = page.description.strip()

    if not title.strip():
        return ValidationResult(False, "missing_title", title, company)
    if not description:
        return ValidationResult(False, "missing_description", title, company)
    if len(description) < min_description_chars:
        return ValidationResult(False, "description_too_short", title, company)
    return ValidationResult(True, None, title, company)
