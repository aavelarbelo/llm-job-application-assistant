import pytest

from jobpipe.config import PIPELINE_DIR
from jobpipe.pages import LocalPageSource, ParsedPage, detect_work_model, parse_job_page
from jobpipe.validate import validate_page

PAGES = PIPELINE_DIR / "sample_data" / "pages"


def _page(job_id: str) -> ParsedPage:
    return parse_job_page((PAGES / f"{job_id}.html").read_text(encoding="utf-8"))


def test_parse_sample_page():
    page = _page("4000000001")
    assert page.title == "Junior Data Engineer"
    assert page.company == "Northwind Analytics"
    assert page.location == "Porto, Porto, Portugal"
    assert page.seniority_level == "Entry level"
    assert page.employment_type == "Full-time"
    assert not page.is_closed
    # Only the recruiter's text: no button label, no script, no criteria list.
    assert "Show more" not in page.description
    assert "window.sample" not in page.description
    assert "Seniority level" not in page.description
    assert page.description.splitlines()[0].startswith("Northwind Analytics is a fictional")


def test_closed_posting_is_detected():
    assert _page("4000000007").is_closed


def test_empty_html_parses_to_empty_page():
    assert parse_job_page("") == ParsedPage()


def test_local_source_missing_file_is_404():
    result = LocalPageSource(PAGES).fetch("4999999999")
    assert result.http_status == 404 and result.content == ""


@pytest.mark.parametrize(
    ("location", "description", "expected"),
    [
        ("Porto (Hybrid)", "Fully remote team", "hybrid"),  # location tag wins
        ("Porto", "Hybrid model, 2 days remote", "hybrid"),
        ("Porto", "Trabalho remoto em Portugal", "remote"),
        ("Lisboa", "Função presencial", "on_site"),
        ("Porto", "Build pipelines", "unknown"),
    ],
)
def test_detect_work_model(location, description, expected):
    assert detect_work_model(location, description) == expected


# --- validation (v1 bug 2: blank postings logged as low fit) -------------------------------


def test_blank_posting_is_an_error_not_a_low_score():
    result = validate_page(_page("4000000004"), "Junior BI Developer", "Tailspin Retail", 200)
    assert not result.ok
    assert result.reason == "missing_description"


def test_completely_empty_page_without_email_title_is_missing_title():
    result = validate_page(ParsedPage(), None, None, 200)
    assert (result.ok, result.reason) == (False, "missing_title")


def test_email_title_is_used_when_page_has_none():
    page = ParsedPage(description="x" * 300)
    result = validate_page(page, "Data Analyst", "Fabrikam Bank", 200)
    assert result.ok and result.title == "Data Analyst" and result.company == "Fabrikam Bank"


def test_very_short_description_is_an_error():
    page = ParsedPage(title="Data Analyst", description="Apply now.")
    assert validate_page(page, None, None, 200).reason == "description_too_short"


def test_valid_page_passes_and_page_wins_over_email():
    result = validate_page(_page("4000000001"), "Old title", "Old company", 200)
    assert result.ok and result.reason is None
    assert (result.title, result.company) == ("Junior Data Engineer", "Northwind Analytics")
