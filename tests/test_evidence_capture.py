"""Evidence capture (2026-12-11, approved by the user): raw bytes and hashes kept for
every fetched page, binary documents never decoded, retries with Retry-After, a
per-run record of hosts that keep failing, a network off switch, an approved replay
snapshot, csrc.nist.gov allowed, and one versioned normaliser for quotes with a
near-match hint. No test here touches the network."""

from __future__ import annotations

import datetime
import email.utils
import hashlib
import io
import json
import time
import urllib.error
from pathlib import Path

import pytest

from schemas.registry import load_registry
from scripts import fetch_page, selfcheck
from scripts import watch_fetch as wf
from helpers_fetch import stamp

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "extract"
HOSTS = ["www.fedramp.gov", "fedramp.gov", "csrc.nist.gov"]
URL = "https://www.fedramp.gov/rules/"
NOW = datetime.datetime(2026, 12, 11, 12, 0, tzinfo=datetime.timezone.utc)
HTML = (FIXTURES / "release.html").read_bytes()
NO_WAIT = lambda seconds: None  # noqa: E731


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ("DA_NO_NETWORK", "DA_REPLAY_DIR", "DA_HOST_HEALTH"):
        monkeypatch.delenv(name, raising=False)


def reply_with(body: bytes, content_type: str | None = None):
    def get(url, hosts, **kw):
        return {"status": 200, "body": body, "etag": None, "last_modified": None, "content_type": content_type}
    return get


def must_not_call(*args, **kwargs):
    raise AssertionError("the network was used")


# --- fixture pages ------------------------------------------------------------------------


def test_navigation_text_is_kept_and_a_table_row_is_one_line():
    text = fetch_page.page_text(HTML, "text/html; charset=utf-8")
    assert "Latest Rules (CR26.v99)" in text
    assert "\nCertification Data Sharing (CDS) | July 4, 2026 | February 1, 2028\n" in text
    assert "Rule | Start | End" in text
    assert "not page text" not in text


def tiny_pdf() -> bytes:
    """A one-page PDF, built here so the repository holds no binary file."""
    return (b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
            b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n"
            b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 144] >>\nendobj\n"
            b"trailer\n<< /Root 1 0 R >>\n%%EOF\n")


def tiny_workbook() -> bytes:
    """A minimal .xlsx (a zip with a workbook part), built in memory."""
    import zipfile
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as book:
        book.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types/>')
        book.writestr("xl/workbook.xml", '<?xml version="1.0"?><workbook/>')
    return buffer.getvalue()


@pytest.mark.parametrize("make, suffix", [(tiny_pdf, ".pdf"), (tiny_workbook, ".xlsx")])
def test_a_pdf_or_workbook_is_saved_as_binary_and_never_decoded(tmp_path, monkeypatch, make, suffix):
    body = make()
    monkeypatch.setattr(fetch_page.wf, "http_get", reply_with(body))
    monkeypatch.setattr(fetch_page, "page_text", must_not_call)       # decoding would call this
    out = tmp_path / "doc.txt"
    result = fetch_page.fetch(URL, out, HOSTS, now=NOW)
    assert result["ok"] and result["binary"] and result["extractor_version"] == fetch_page.EXTRACTOR_VERSION
    assert (tmp_path / f"doc{suffix}").read_bytes() == body
    assert result["body_sha256"] == "sha256:" + hashlib.sha256(body).hexdigest()
    assert not out.exists()


@pytest.mark.parametrize("body, content_type, suffix", [
    (b"\n\n%PDF-1.4 junk first", None, ".pdf"),                 # a few bytes before the magic
    (b"not magic at all", "application/pdf", ".pdf"),            # the header says so
    (b"PK\x03\x04word", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", ".docx"),
    (b"\xd0\xcf\x11\xe0\xa1\xb1", None, ".xls"),
    (b"abc\x00def", "application/octet-stream", ".bin"),
    (b"<html><body><p>hi</p></body></html>", "text/html", None),
    (b"plain words", "text/plain", None),
])
def test_binary_is_decided_from_magic_bytes_and_content_type(body, content_type, suffix):
    assert fetch_page.binary_suffix(body, content_type) == suffix


def test_a_page_keeps_its_raw_bytes_and_records_hashes_and_versions(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch_page.wf, "http_get", reply_with(HTML, "text/html"))
    out = tmp_path / "fetched" / "fedramp-latest-rules.txt"
    result = fetch_page.fetch(URL, out, HOSTS, now=NOW)
    assert result["ok"] and result["raw_file"] == "fedramp-latest-rules.raw/1.html.raw"
    fetch_page.fetch("https://fedramp.gov/other", out, HOSTS, now=NOW, append=True)
    pages = json.loads((out.parent / "fedramp-latest-rules.fetch.json").read_text())["pages"]
    assert [page["raw_file"] for page in pages] == ["fedramp-latest-rules.raw/1.html.raw",
                                                    "fedramp-latest-rules.raw/2.html.raw"]
    first = pages[0]
    assert (out.parent / first["raw_file"]).read_bytes() == HTML
    assert first["body_sha256"] == "sha256:" + hashlib.sha256(HTML).hexdigest()
    text = fetch_page.page_text(HTML, "text/html")
    assert first["text_sha256"] == "sha256:" + hashlib.sha256(text.encode()).hexdigest()
    assert first["extractor_version"] == "fetch_page/2" and first["content_type"] == "text/html"
    # selfcheck does not read the raw bytes as a saved page
    assert all(path.suffix != ".raw" for path in selfcheck.saved_files(out.parent))
    fetch_page.fetch(URL, out, HOSTS, now=NOW)                  # a fresh fetch clears old raw files
    assert sorted(p.name for p in (out.parent / "fedramp-latest-rules.raw").iterdir()) == ["1.html.raw"]


# --- retries ------------------------------------------------------------------------------


class FakeResponse:
    def __init__(self, body: bytes, content_type: str):
        self.status, self._body = 200, io.BytesIO(body)
        self.headers = {"Content-Type": content_type, "Content-Length": str(len(body))}

    def read(self, limit=None):
        return self._body.read(limit)

    def close(self):
        pass


def opener(*replies):
    """A fake open_url: each call takes the next reply; an int is an HTTP error status,
    a (status, retry_after) pair one with a Retry-After header, 'timeout' a timeout."""
    queue, calls = list(replies), []

    def open_url(request, timeout):
        calls.append(request.full_url)
        item = queue.pop(0)
        if item == "timeout":
            raise TimeoutError("The read operation timed out")
        if isinstance(item, (int, tuple)):
            code, after = item if isinstance(item, tuple) else (item, None)
            headers = {"Retry-After": after} if after is not None else {}
            raise urllib.error.HTTPError(request.full_url, code, "no", headers, None)
        return item
    open_url.calls = calls
    return open_url


def test_a_429_is_retried_waiting_as_retry_after_says_in_seconds_or_as_a_date(tmp_path):
    waits = []
    date = email.utils.format_datetime(NOW + datetime.timedelta(seconds=7), usegmt=True)
    net = opener((429, "5"), (503, date), FakeResponse(HTML, "text/html"))
    result = fetch_page.fetch(URL, tmp_path / "a.txt", HOSTS, open_url=net, sleep=waits.append, now=NOW)
    assert result["ok"] and result["attempts"] == 3 and waits == [5.0, 7.0]
    assert result["content_type"] == "text/html"


def test_retry_after_is_capped_and_backoff_grows_with_jitter_up_to_its_cap():
    assert fetch_page.retry_after_seconds("3600", NOW) == fetch_page.RETRY_AFTER_CAP_SECONDS
    assert fetch_page.retry_after_seconds("soon", NOW) is None
    assert fetch_page.retry_after_seconds(None, NOW) is None
    assert fetch_page.backoff_seconds(0, rng=lambda: 0.0) == 2.0
    assert fetch_page.backoff_seconds(1, rng=lambda: 1.0) == 6.0
    assert fetch_page.backoff_seconds(9, rng=lambda: 1.0) == fetch_page.BACKOFF_CAP_SECONDS


def test_timeouts_are_retried_twice_with_backoff_then_reported(tmp_path):
    waits = []
    net = opener("timeout", "timeout", "timeout")
    result = fetch_page.fetch(URL, tmp_path / "a.txt", HOSTS, open_url=net, sleep=waits.append,
                              now=NOW, rng=lambda: 0.0)
    assert result["failure"] == "timeout" and result["attempts"] == 3 and len(net.calls) == 3
    assert waits == [2.0, 4.0]


def test_a_403_or_404_is_not_retried(tmp_path):
    for code, kind in ((403, "refused"), (404, "not-found")):
        net = opener(code)
        result = fetch_page.fetch(URL, tmp_path / "a.txt", HOSTS, open_url=net, sleep=NO_WAIT, now=NOW)
        assert result["failure"] == kind and len(net.calls) == 1


def test_http_get_keeps_its_old_reply_unless_headers_are_asked_for():
    reply = wf.http_get(URL, HOSTS, open_url=opener(FakeResponse(b"x", "text/plain")), sleep=NO_WAIT)
    assert set(reply) == {"status", "body", "etag", "last_modified"}
    reply = wf.http_get(URL, HOSTS, open_url=opener(FakeResponse(b"x", "text/plain")), sleep=NO_WAIT,
                        with_headers=True)
    assert reply["content_type"] == "text/plain"


# --- host health ---------------------------------------------------------------------------


def test_a_host_that_failed_three_times_in_this_run_is_not_tried_again(tmp_path, monkeypatch):
    health = tmp_path / "health.json"
    monkeypatch.setenv("DA_HOST_HEALTH", str(health))
    for _ in range(3):
        net = opener("timeout", "timeout", "timeout")
        assert fetch_page.fetch(URL, tmp_path / "a.txt", HOSTS, open_url=net, sleep=NO_WAIT, now=NOW)["failure"] == "timeout"
    record = json.loads(health.read_text())["www.fedramp.gov"]
    assert record == {"failures": 3, "last": "timeout", "at": "2026-12-11T12:00:00Z"}
    net = opener()
    result = fetch_page.fetch("https://www.fedramp.gov/x", tmp_path / "a.txt", HOSTS, open_url=net, now=NOW)
    assert result["failure"] == "timeout" and result["detail"] == "host marked down earlier in this run"
    assert net.calls == []
    # another host is still tried, and a success resets a host's count
    ok = fetch_page.fetch("https://fedramp.gov/x", tmp_path / "b.txt", HOSTS,
                          open_url=opener(FakeResponse(HTML, "text/html")), now=NOW)
    assert ok["ok"]
    data = json.loads(health.read_text())
    assert data["fedramp.gov"]["failures"] == 0
    data["www.fedramp.gov"]["failures"] = 2
    health.write_text(json.dumps(data))
    assert fetch_page.fetch(URL, tmp_path / "a.txt", HOSTS, open_url=opener(FakeResponse(HTML, "text/html")),
                            now=NOW)["ok"]
    assert json.loads(health.read_text())["www.fedramp.gov"]["failures"] == 0


# --- network off ---------------------------------------------------------------------------


def test_no_network_makes_no_request_and_is_not_a_blocked_kind(tmp_path, monkeypatch, capsys):
    from schemas.verdict import SOURCE_UNREACHABLE_KINDS
    monkeypatch.setenv("DA_NO_NETWORK", "1")
    monkeypatch.setattr(fetch_page.wf, "http_get", must_not_call)
    assert fetch_page.main([URL, "--out", str(tmp_path / "a.txt")]) == 2
    line = json.loads(capsys.readouterr().out)
    assert line["failure"] == "not-allowed" and line["detail"] == "network disabled for this run (DA_NO_NETWORK)"
    assert "not-allowed" not in SOURCE_UNREACHABLE_KINDS
    assert not (tmp_path / "a.txt").exists()


# --- replay --------------------------------------------------------------------------------


def snapshot_folder(tmp_path: Path, approved: bool = True) -> Path:
    folder = tmp_path / "snap"
    (folder / "pages").mkdir(parents=True)
    (folder / "pages" / "rules.html").write_bytes(HTML)
    (folder / "index.json").write_text(json.dumps({"pages": [
        {"url": URL, "file": "pages/rules.html", "content_type": "text/html",
         "captured_at": "2026-12-01T09:00:00Z", "approved_by": "[Approver]", "approved": approved}]}))
    return folder


def test_a_replayed_page_is_served_from_the_snapshot_and_marked(tmp_path, monkeypatch):
    monkeypatch.setenv("DA_REPLAY_DIR", str(snapshot_folder(tmp_path)))
    monkeypatch.setenv("DA_NO_NETWORK", "1")                     # replay needs no network
    monkeypatch.setattr(fetch_page.wf, "http_get", must_not_call)
    out = tmp_path / "fetched" / "fedramp-latest-rules.txt"
    result = fetch_page.fetch(URL, out, HOSTS, now=NOW)
    assert result["ok"] and result["replay"] is True and result["captured_at"] == "2026-12-01T09:00:00Z"
    first = out.read_text().splitlines()[0]
    assert first == f"--- {URL} --- (replayed snapshot captured 2026-12-01T09:00:00Z)"
    page = json.loads((out.parent / "fedramp-latest-rules.fetch.json").read_text())["pages"][0]
    assert page["replay"] is True and (out.parent / page["raw_file"]).read_bytes() == HTML


def test_a_url_not_in_the_snapshot_or_not_approved_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch_page.wf, "http_get", must_not_call)
    monkeypatch.setenv("DA_REPLAY_DIR", str(snapshot_folder(tmp_path)))
    missing = fetch_page.fetch("https://www.fedramp.gov/elsewhere", tmp_path / "a.txt", HOSTS, now=NOW)
    assert (missing["failure"], missing["detail"]) == ("not-allowed", "not recorded in the replay snapshot")
    monkeypatch.setenv("DA_REPLAY_DIR", str(snapshot_folder(tmp_path / "u", approved=False)))
    unapproved = fetch_page.fetch(URL, tmp_path / "a.txt", HOSTS, now=NOW)
    assert (unapproved["failure"], unapproved["detail"]) == ("not-allowed", "not recorded in the replay snapshot")
    assert not (tmp_path / "a.txt").exists()


def test_a_replay_entry_cannot_point_outside_its_folder(tmp_path, monkeypatch):
    folder = snapshot_folder(tmp_path)
    index = json.loads((folder / "index.json").read_text())
    index["pages"][0]["file"] = "../outside.html"
    (tmp_path / "outside.html").write_bytes(HTML)
    (folder / "index.json").write_text(json.dumps(index))
    monkeypatch.setenv("DA_REPLAY_DIR", str(folder))
    assert fetch_page.fetch(URL, tmp_path / "a.txt", HOSTS, now=NOW)["failure"] == "not-allowed"


def test_snapshot_adds_an_unapproved_entry(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(fetch_page.wf, "http_get", reply_with(HTML, "text/html"))
    monkeypatch.setattr(fetch_page.wf, "load_config", lambda path: {"allowed_hosts": HOSTS})
    into = tmp_path / "snap"
    assert fetch_page.main(["--snapshot", URL, "--into", str(into)]) == 0
    entry = json.loads((into / "index.json").read_text())["pages"][0]
    assert entry["url"] == URL and entry["approved"] is False and entry["approved_by"] == ""
    assert (into / entry["file"]).read_bytes() == HTML and entry["file"].endswith(".html")
    monkeypatch.setenv("DA_REPLAY_DIR", str(into))                # not served until approved
    assert fetch_page.fetch(URL, tmp_path / "a.txt", HOSTS)["failure"] == "not-allowed"
    with pytest.raises(SystemExit):
        fetch_page.main(["--snapshot", URL])                       # --into is needed


# --- csrc.nist.gov -------------------------------------------------------------------------


def test_csrc_nist_gov_is_an_allowed_host():
    assert "csrc.nist.gov" in wf.load_config()["allowed_hosts"]
    assert wf.check_host("https://csrc.nist.gov/pubs/fips/140-3/final", wf.load_config()["allowed_hosts"])


# --- the normaliser and the near-match hint -------------------------------------------------


@pytest.mark.parametrize("raw, expected", [
    ("The provider’s plan — “must” be current", "the provider's plan - \"must\" be current"),
    ("zero​width﻿ and\xa0no-break", "zerowidth and no-break"),
    ("**Bold** and __under__ and `code`", "bold and under and code"),
    ("## Heading\n> quoted\n- item one\n* item two", "heading quoted item one item two"),
    ("See [the rules](https://www.fedramp.gov/rules/) now", "see the rules now"),
    ("Ｆｕｌｌ width  \t\n spaced", "full width spaced"),
    ("MUST Report", "must report"),
])
def test_the_normaliser(raw, expected):
    assert selfcheck.squash(raw) == expected
    assert selfcheck.NORMALISER_VERSION == "selfcheck-normalise/2"


def test_a_page_and_a_quote_go_through_the_same_normaliser():
    page = selfcheck.Page(Path("x.txt"), "# Rules\n**Providers MUST** report within\n72 hours.")
    assert selfcheck.pages_with("providers must report within 72 hours", [page]) == [page]
    assert selfcheck.pages_with("providers should report within 72 hours", [page]) == []


REGISTRY = load_registry()
ENTRY = next(e for e in REGISTRY.entries if e.id == "fedramp-notices")


def factcheck_problems(tmp_path: Path, quote: str, page: str) -> list[dict]:
    verdict = {"claim_id": "C1", "verdict": "Contradicted", "tier": "T3", "source_id": "fedramp-notices",
               "url": ENTRY.url, "quote": quote, "source_version": "NTC-0002",
               "retrieved_at": "2026-12-05T19:00:00Z", "rationale": "r", "check_status": "machine-checked"}
    (tmp_path / "fetched").mkdir()
    (tmp_path / "fetched" / "fedramp-notices.txt").write_text(page)
    stamp(tmp_path / "fetched", [verdict])
    path = tmp_path / "factcheck.json"
    path.write_text(json.dumps({"decision_id": "d1", "as_of": "2026-12-05",
                                "sources_checked_on": "2026-12-05", "verdicts": [verdict]}))
    return selfcheck.check_factcheck(path, registry=REGISTRY,
                                     now=datetime.datetime(2026, 12, 5, 20, 0, tzinfo=datetime.timezone.utc))


PAGE = ("FedRAMP Notices\n\nNTC-0002\nThe proposed rules from RFC-0019 Reporting Assessment Costs will not "
        "be finalized or\nimplemented by FedRAMP. Providers must keep their packages current.\n")


def test_a_near_miss_still_fails_but_shows_the_nearest_text(tmp_path):
    quote = "The proposed rules from RFC-0019 Reporting Assesment Costs will not be finalized or implemented"
    found = [p for p in factcheck_problems(tmp_path, quote, PAGE) if p["code"] == "quote-not-in-saved-page"]
    assert len(found) == 1
    message = found[0]["message"]
    assert "nearest text on the page (ratio 0.9" in message
    assert "reporting assessment costs will not be finalized or implemented" in message


def test_a_quote_far_from_the_page_gets_no_hint(tmp_path):
    found = [p for p in factcheck_problems(tmp_path, "Agencies should rotate keys every ninety days.", PAGE)
             if p["code"] == "quote-not-in-saved-page"]
    assert len(found) == 1 and "nearest text" not in found[0]["message"]


def test_the_near_match_is_quick_on_a_large_page():
    filler = " ".join(f"word{i} lorem ipsum dolor sit amet" for i in range(20000))     # about 500 KB
    sentence = ("Cloud service providers must report every confirmed incident affecting federal "
                "information to the agency and to FedRAMP within 72 hours of discovery.")
    page = selfcheck.Page(Path("big.txt"), filler + " " + sentence + " " + filler)
    started = time.monotonic()
    near = selfcheck.near_match(sentence.replace("must", "should"), [page])
    assert time.monotonic() - started < 5
    assert near is not None and near[0] >= selfcheck.NEAR_MATCH_RATIO
    assert "providers must report every confirmed incident" in near[1]
