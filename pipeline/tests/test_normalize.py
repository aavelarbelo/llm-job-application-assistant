import pytest

from jobpipe.normalize import dedupe_key, normalize_company, normalize_title


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Junior Data Engineer", "junior data engineer"),
        ("Junior Data Engineer (m/f/d)", "junior data engineer"),
        ("Junior Data Engineer m/f", "junior data engineer"),
        ("Jr. Data Engineer", "junior data engineer"),
        ("  JUNIOR   Data-Engineer  ", "junior data engineer"),
        ("Engenheiro de Dados Júnior (H/M)", "engenheiro de dados junior"),
        ("Graduate Programme – Data Analytics", "graduate programme data analytics"),
        ("Data Analyst [Remote]", "data analyst"),
        (None, ""),
    ],
)
def test_normalize_title(raw, expected):
    assert normalize_title(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Northwind Analytics", "northwind analytics"),
        ("Northwind Analytics, Lda.", "northwind analytics"),
        ("Northwind Analytics S.A.", "northwind analytics"),
        ("NORTHWIND ANALYTICS UNIPESSOAL LDA", "northwind analytics"),
        ("Contoso GmbH", "contoso"),
        ("Co Data Lda", "co data"),  # a leading "Co" is part of the name
        ("Fábrica de Dados", "fabrica de dados"),
    ],
)
def test_normalize_company(raw, expected):
    assert normalize_company(raw) == expected


def test_same_role_under_variants_has_the_same_key():
    a = dedupe_key("Northwind Analytics", "Junior Data Engineer")
    b = dedupe_key("Northwind Analytics, Lda.", "Junior Data Engineer (m/f/d)")
    assert a == b and a is not None


def test_different_roles_or_companies_have_different_keys():
    base = dedupe_key("Northwind Analytics", "Junior Data Engineer")
    assert dedupe_key("Northwind Analytics", "Junior Data Analyst") != base
    assert dedupe_key("Contoso Energy", "Junior Data Engineer") != base


def test_missing_company_or_title_gives_no_key():
    # Without both parts, two different jobs could collide: dedupe by job id only.
    assert dedupe_key(None, "Junior Data Engineer") is None
    assert dedupe_key("Northwind Analytics", "") is None
