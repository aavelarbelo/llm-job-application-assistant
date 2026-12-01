from email.message import EmailMessage

import pytest

from jobpipe.config import PIPELINE_DIR
from jobpipe.extract import canonical_link, extract_mentions
from jobpipe.sources import EmlSource, get_source, raw_alert_from_bytes

ALERTS = PIPELINE_DIR / "sample_data" / "alerts"


def _email(html: str | None = None, text: str = "", message_id: str | None = "<t@x.invalid>"):
    msg = EmailMessage()
    msg["Subject"] = "test"
    if message_id:
        msg["Message-ID"] = message_id
    msg.set_content(text or "no links here")
    if html is not None:
        msg.add_alternative(html, subtype="html")
    return bytes(msg)


def test_sample_alert_a_reads_ids_titles_companies_locations():
    mentions = extract_mentions((ALERTS / "2026-12-01_alert-a.eml").read_bytes())
    assert [m.job_id for m in mentions] == ["4000000001", "4000000002", "4000000003", "4000000004"]
    first = mentions[0]
    assert (first.title, first.company, first.location) == (
        "Junior Data Engineer",
        "Northwind Analytics",
        "Porto, Portugal (Hybrid)",
    )
    assert [m.position for m in mentions] == [1, 2, 3, 4]


def test_logo_link_and_title_link_to_same_job_give_one_mention():
    # Each sample card links the job twice (logo + title): still one mention per job id.
    mentions = extract_mentions((ALERTS / "2026-12-01_alert-a.eml").read_bytes())
    assert len({m.job_id for m in mentions}) == len(mentions)


def test_card_without_readable_text_still_yields_the_job_id():
    mentions = extract_mentions((ALERTS / "2026-12-01_alert-b.eml").read_bytes())
    last = mentions[-1]
    assert last.job_id == "4000000009"
    assert last.title is None and last.company is None


def test_tracking_parameters_are_dropped_from_the_link():
    assert canonical_link("4000000001") == "https://www.linkedin.com/jobs/view/4000000001/"


def test_plain_text_only_email():
    raw = _email(
        text="See https://www.linkedin.com/comm/jobs/view/1234567/?x=1 and "
        "https://www.linkedin.com/jobs/view/7654321/"
    )
    assert [m.job_id for m in extract_mentions(raw)] == ["1234567", "7654321"]


def test_email_without_job_links_returns_nothing():
    assert extract_mentions(_email(html="<p>Your weekly LinkedIn digest</p>")) == []


def test_short_numbers_are_not_job_ids():
    raw = _email(html='<a href="https://www.linkedin.com/jobs/view/12345/">x</a>')
    assert extract_mentions(raw) == []


def test_message_id_is_read_and_missing_one_falls_back_to_hash():
    assert raw_alert_from_bytes(_email(), "eml", "f.eml").message_id == "<t@x.invalid>"
    no_id = raw_alert_from_bytes(_email(message_id=None), "eml", "f.eml")
    assert no_id.message_id.startswith("sha256:")
    # Stable: the same bytes give the same id on every run.
    assert (
        raw_alert_from_bytes(_email(message_id=None), "eml", "f.eml").message_id == no_id.message_id
    )


def test_eml_source_reads_sample_folder_in_name_order():
    alerts = EmlSource(ALERTS).read()
    assert [a.source_ref for a in alerts] == ["2026-12-01_alert-a.eml", "2026-12-01_alert-b.eml"]
    assert all(a.source == "eml" for a in alerts)


def test_unknown_ingest_mode_is_rejected():
    with pytest.raises(ValueError):
        get_source("imap", ALERTS, "label")


def test_gmail_mode_is_not_available_yet():
    with pytest.raises(NotImplementedError):
        get_source("gmail", ALERTS, "vagas-linkedin").read()
