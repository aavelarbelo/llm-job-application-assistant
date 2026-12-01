import pytest

from jobpipe.config import PIPELINE_DIR
from jobpipe.prefilter import apply_prefilter, load_rules

RULES_V1 = load_rules(PIPELINE_DIR / "rules" / "prefilter_v1.yaml")
RULES_V2 = load_rules(PIPELINE_DIR / "rules" / "prefilter_v2.yaml")


def run(
    rules=RULES_V2,
    title="Junior Data Engineer",
    level="Entry level",
    description="Python and SQL.",
    closed=False,
):
    return apply_prefilter(
        rules, title=title, seniority_level=level, description=description, is_closed=closed
    )


def test_versions_are_read_from_the_files():
    assert (RULES_V1.version, RULES_V2.version) == ("1", "2")


@pytest.mark.parametrize(
    "title",
    [
        "Senior Data Engineer",
        "Sénior Data Analyst",
        "Sr. Data Analyst",
        "Data Team Lead",
        "Principal Engineer",
        "BI Manager",
        "Head of Data",
        "Staff Engineer",
        "Data Architect",
        "Arquiteto de Dados",
        "Gestor de Projeto",
    ],
)
def test_title_rule_discards(title):
    result = run(title=title)
    assert not result.passed and result.reason.startswith("title:")


@pytest.mark.parametrize(
    "title",
    [
        "Junior Data Engineer",
        "Data Analyst Intern",
        "Graduate Programme - Data Analytics",
        "Leading Data Analyst Trainee",  # "leading" is not "lead"
        "Data Engineer",
    ],
)
def test_title_rule_keeps(title):
    assert run(title=title).passed


@pytest.mark.parametrize("level", ["Mid-Senior level", "Director", "Executive", "Pleno"])
def test_level_rule_discards(level):
    result = run(level=level)
    assert not result.passed and result.reason == f"level: {level}"


@pytest.mark.parametrize("level", ["Entry level", "Internship", "Associate", "Not Applicable", ""])
def test_level_rule_keeps(level):
    assert run(level=level).passed


@pytest.mark.parametrize(
    "text",
    [
        "You have 3+ years of experience",
        "5 + years in data",
        "at least 3 years with SQL",
        "minimum of 4 years",
        "mínimo de 5 anos de experiência",
        "pelo menos 3 anos",
        "mais de 10 anos",
        "12+ years",
    ],
)
def test_years_rule_discards(text):
    result = run(description=text)
    assert not result.passed and result.reason.startswith("years:")


@pytest.mark.parametrize(
    "text",
    [
        "2+ years is a plus",
        "1-4 years required",  # v1 let this one through too (scored 38)
        "at least 2 years",
        "no experience required",
        "30 days of holidays",
    ],
)
def test_years_rule_keeps(text):
    assert run(description=text).passed


def test_closed_posting_discarded_in_v2_only():
    assert run(closed=True).reason == "closed"
    assert run(rules=RULES_V1, closed=True).passed


def test_rule_order_level_before_title_before_years():
    result = run(title="Senior Data Engineer", level="Mid-Senior level", description="3+ years")
    assert result.reason.startswith("level:")


def test_unknown_field_in_rules_file_is_rejected(tmp_path):
    path = tmp_path / "bad.yaml"
    path.write_text('version: "9"\nrules:\n  - {name: x, field: salary, pattern: "x"}\n')
    with pytest.raises(ValueError):
        load_rules(path)
