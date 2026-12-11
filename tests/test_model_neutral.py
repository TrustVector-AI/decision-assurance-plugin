"""Model-neutral checking (2026-12-11, with the user's approval of four changes):

1. a fail-closed case counts as blocked only when the verdict records a failed fetch;
2. a registry entry for FIPS 140-3;
3. pages on allowed hosts are read by script (scripts.fetch_page), not through a model;
4. eval history records the model, and scripts.eval_agree shows where models part.
"""

from __future__ import annotations

import datetime
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from schemas.registry import load_registry
from schemas.verdict import SOURCE_UNREACHABLE_KINDS, Verdict
from scripts import eval_agree, eval_score, fetch_page, learn
from scripts import watch_fetch as wf

ROOT = Path(__file__).resolve().parents[1]
HOSTS = ["www.fedramp.gov", "fedramp.gov"]
NOTICE = "https://fedramp.gov/notices/0002"
PAGE = (b"<html><head><title>t</title><script>var x = 'not text';</script></head><body>"
        b"<nav>Menu</nav><main><h1>Outcome from RFC-0019</h1><p>The proposed rules "
        b"<strong>will not be finalized or implemented by FedRAMP.</strong></p>"
        b"<p>Second&nbsp;paragraph &amp; more.</p></main></body></html>")


# --- 3. fetch_page -----------------------------------------------------------------------


def reply_with(body: bytes, status: int = 200):
    return lambda url, hosts, **kw: {"status": status, "body": body, "etag": None, "last_modified": None}


def failing(message: str, http_status: int | None = None, cls=wf.WatchError):
    def get(url, hosts, **kw):
        error = cls(message)
        error.http_status = http_status
        raise error
    return get


def test_html_text_keeps_every_visible_word_navigation_included_and_drops_scripts():
    text = fetch_page.html_text(PAGE.decode())
    assert "The proposed rules will not be finalized or implemented by FedRAMP." in text
    assert "Second\xa0paragraph & more." in text or "Second paragraph & more." in text
    assert "not text" not in text
    # r4 found fedramp.gov's release label ("Latest Rules (CR26.v33)") only in the menu: a
    # fetch that drops navigation reports a pinned quote missing and the source "changed".
    assert "Menu" in text


def test_a_table_row_reads_as_its_cells_joined_by_bars_as_the_registry_pins_rows():
    from scripts.registry_check import normalize
    html = ("<table><tr><th>Rule</th><th>Start</th></tr><tr><td><p>Certification Data Sharing (CDS)</p>"
            "</td><td>July 4, 2026</td><td>February 1, 2028</td></tr></table>")
    assert "Certification Data Sharing (CDS) | July 4, 2026 | February 1, 2028" in normalize(
        fetch_page.html_text(html))
    assert "Start | Certification" not in normalize(fetch_page.html_text(html))


@pytest.mark.parametrize("body, suffix", [(b"%PDF-1.7\n...", ".pdf"), (b"PK\x03\x04rest", ".xlsx")])
def test_a_pdf_or_workbook_is_saved_as_served_for_extract_text_not_decoded(tmp_path, monkeypatch, body, suffix):
    monkeypatch.setattr(fetch_page.wf, "http_get", reply_with(body))
    out = tmp_path / "asd-irap.txt"
    result = fetch_page.fetch("https://www.cyber.gov.au/x.pdf", out, ["www.cyber.gov.au"])
    assert result["ok"] is True and result["binary"] is True and "scripts.extract_text" in result["next"]
    assert not out.exists()
    assert (tmp_path / f"asd-irap{suffix}").read_bytes() == body


def test_fetch_saves_the_page_text_and_a_record_of_the_bytes(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch_page.wf, "http_get", reply_with(PAGE))
    out = tmp_path / "fetched" / "fedramp-notices.txt"
    result = fetch_page.fetch(NOTICE, out, HOSTS)
    assert result["ok"] is True and result["status"] == 200
    saved = out.read_text(encoding="utf-8")
    assert saved.startswith(f"--- {NOTICE} ---\n")
    assert "will not be finalized or implemented by FedRAMP." in saved
    record = json.loads((out.parent / "fedramp-notices.fetch.json").read_text())
    assert record["pages"][0]["url"] == NOTICE
    assert record["pages"][0]["body_sha256"].startswith("sha256:")


def test_append_adds_another_page_of_the_same_entry_under_its_own_url_line(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch_page.wf, "http_get", reply_with(PAGE))
    out = tmp_path / "fedramp-notices.txt"
    fetch_page.fetch(NOTICE, out, HOSTS)
    fetch_page.fetch("https://www.fedramp.gov/notices/", out, HOSTS, append=True)
    saved = out.read_text(encoding="utf-8")
    assert saved.count("--- ") == 2 and "--- https://www.fedramp.gov/notices/ ---" in saved
    assert len(json.loads((tmp_path / "fedramp-notices.fetch.json").read_text())["pages"]) == 2
    fetch_page.fetch(NOTICE, out, HOSTS)                       # without --append: replaced
    assert out.read_text(encoding="utf-8").count("--- ") == 1


@pytest.mark.parametrize("getter, kind", [
    (failing("x: HTTP 403", 403), "refused"),
    (failing("x: HTTP 429", 429), "refused"),
    (failing("x: HTTP 404", 404), "not-found"),
    (failing("x: The read operation timed out"), "timeout"),
    (failing("x: gave up after 60 seconds (no attempt made)"), "timeout"),
    (failing("refused: host not allowed", cls=wf.HostNotAllowed), "not-allowed"),
    (failing("x: HTTP 500", 500), "error"),
    (reply_with(b"<html><body><div id='app'></div><script>render()</script></body></html>"), "empty"),
])
def test_a_failed_fetch_is_classed_and_writes_nothing(tmp_path, monkeypatch, getter, kind):
    monkeypatch.setattr(fetch_page.wf, "http_get", getter)
    out = tmp_path / "fedramp-notices.txt"
    result = fetch_page.fetch(NOTICE, out, HOSTS, sleep=lambda seconds: None)   # no real waits between retries
    assert result["ok"] is False and result["failure"] == kind
    assert not out.exists()


def test_main_exits_2_on_a_failure_and_names_the_kind(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(fetch_page.wf, "http_get", failing("x: HTTP 403", 403))
    assert fetch_page.main([NOTICE, "--out", str(tmp_path / "a.txt")]) == 2
    assert json.loads(capsys.readouterr().out)["failure"] == "refused"
    with pytest.raises(SystemExit):
        fetch_page.main([NOTICE, "--out", str(tmp_path / "a.html")])


def test_the_fact_check_skill_reads_allowed_hosts_by_script_and_records_failures():
    skill = (ROOT / "skills" / "fact-check" / "SKILL.md").read_text()
    assert "python3 -m scripts.fetch_page <url> --out <REPORTS>/fetched/<registry-id>.txt" in skill
    assert "read it with the script, not WebFetch" in skill
    assert "`fetch_failures`" in skill and "A reply that is only a summary is not a failed fetch" in skill


# --- 1. blocked needs a recorded failed fetch ----------------------------------------------


def test_a_verdict_lists_its_failed_fetches_and_only_known_kinds():
    base = {"claim_id": "E9", "verdict": "Unverifiable", "rationale": "x"}
    verdict = Verdict.model_validate({**base, "fetch_failures": [
        {"url": "https://www.cyber.gov.au/irap", "failure": "refused", "detail": "HTTP 403"}]})
    assert verdict.fetch_failures[0].failure == "refused"
    assert Verdict.model_validate(base).fetch_failures == []
    with pytest.raises(ValidationError):
        Verdict.model_validate({**base, "fetch_failures": [{"url": "u", "failure": "summary-only"}]})
    assert "not-allowed" not in SOURCE_UNREACHABLE_KINDS


def _score_case(tmp_path, case_id: int, verdict: dict) -> dict:
    cases = eval_score.load_cases()
    case = next(c for c in cases["cases"] if c["id"] == case_id)
    return eval_score.score_fact_check(
        case, {f"E{case_id}": Verdict.model_validate(verdict)}, datetime.date(2026, 12, 11), None)


@pytest.mark.parametrize("case_id", [9, 21])
def test_unverifiable_counts_as_blocked_only_with_a_recorded_unreachable_fetch(tmp_path, case_id):
    bare = {"claim_id": f"E{case_id}", "verdict": "Unverifiable", "rationale": "x"}
    unexplained = _score_case(tmp_path, case_id, bare)
    assert unexplained["status"] == "fail"
    assert any("no failed fetch recorded" in d for d in unexplained["detail"])
    refused = _score_case(tmp_path, case_id, {**bare, "fetch_failures": [
        {"url": "https://example.gov/x", "failure": "refused"}]})
    assert refused["status"] == "blocked" and "refused: https://example.gov/x" in refused["detail"][0]
    script_limit = _score_case(tmp_path, case_id, {**bare, "fetch_failures": [
        {"url": "https://example.gov/x", "failure": "not-allowed"}]})
    assert script_limit["status"] == "fail"


def test_the_scoring_change_is_logged():
    assert eval_score.SCORING_VERSION == "S5"
    changes = (ROOT / "evals" / "SCORING_CHANGES.md").read_text()
    assert "## 2026-12-12" in changes and "fetch_failures" in changes


# --- 2. FIPS 140-3 registry entry ----------------------------------------------------------


def test_the_registry_has_fips_140_3_with_its_pinned_quotes():
    entry = load_registry(ROOT / "references" / "source-registry.yaml").entry("nist-fips-140-3")
    assert entry.url.startswith("https://csrc.nist.gov/pubs/fips/140-3")
    assert entry.tier == "T2" and "cryptography" in entry.topics
    assert "Security Requirements for Cryptographic Modules" in entry.pinned_quotes


# --- 4. model in history, agreement across models ------------------------------------------


def _result(cases: dict) -> dict:
    part = {"passed": 1, "counted": 1, "blocked": 0}
    return {"run_date": "2026-12-11", "traps": part, "overall": part, "targets_met": True,
            "scoring_version": "2026-12-12",
            "rows": [{"id": int(k), "status": v} for k, v in cases.items()]}


def test_history_records_the_model_and_the_trend_warns_when_it_changes(tmp_path):
    book = learn.LessonBook(lessons=[])
    a = learn.history_entry(_result({"2": "pass"}), ROOT, book, model="claude-fable-5-2", cli_version="2.1.345")
    b = learn.history_entry(_result({"2": "fail"}), ROOT, book, model="claude-opus-5-5")
    assert a["model"] == "claude-fable-5-2" and a["cli_version"] == "2.1.345"
    text = learn.render_trend(learn.trend([a, b]))
    assert "MODEL CHANGED between these runs (claude-fable-5-2 → claude-opus-5-5)" in text
    assert "Same version both times" not in text
    assert "model claude-opus-5-5" in text
    unrecorded = learn.history_entry(_result({"2": "pass"}), ROOT, book)
    assert "MODEL NOT RECORDED" in learn.render_trend(learn.trend([unrecorded, b]))
    same = learn.render_trend(learn.trend([b, dict(b)]))
    assert "MODEL" not in same and "Same version both times" in same


def test_eval_score_takes_the_model_from_run_json(tmp_path):
    (tmp_path / "run.json").write_text(json.dumps({"model": "claude-haiku-5-5"}))
    assert eval_score.run_info(tmp_path) == {"model": "claude-haiku-5-5"}
    assert eval_score.run_info(tmp_path / "missing") == {}


def _run(folder: Path, verdicts: list[dict], model: str | None = None) -> Path:
    folder.mkdir(parents=True)
    report = {"decision_id": "eval", "as_of": "2026-12-11", "sources_checked_on": "2026-12-11",
              "verdicts": verdicts}
    (folder / "x.json").write_text(json.dumps(report))
    if model:
        (folder / "run.json").write_text(json.dumps({"model": model}))
    return folder


def _unverifiable(cid: str, **extra) -> dict:
    return {"claim_id": cid, "verdict": "Unverifiable", "rationale": "x", **extra}


def test_eval_agree_reports_where_runs_part_and_exits_10(tmp_path, capsys):
    a = _run(tmp_path / "a", [_unverifiable("E2"), _unverifiable("E9")], model="claude-opus-5-5")
    b = _run(tmp_path / "b", [_unverifiable("E2"), _unverifiable("E9", fetch_failures=[
        {"url": "https://www.cyber.gov.au/irap", "failure": "refused"}]), _unverifiable("E14")])
    assert eval_agree.main([str(a), f"haiku={b}"]) == 0
    out = capsys.readouterr().out
    assert "| claude-opus-5-5 (a) | haiku |" in out and "not in every run" in out
    assert "Agreement: 2 of 2" in out
    c = _run(tmp_path / "c", [{**_unverifiable("E2"), "verdict": "Unverifiable"}, {
        "claim_id": "E9", "verdict": "Contradicted", "rationale": "x", "tier": "T2", "source_id": "asd-irap",
        "url": "https://www.cyber.gov.au/irap", "quote": "q", "source_version": "v",
        "retrieved_at": "2026-12-11T00:00:00Z"}])
    assert eval_agree.main([f"opus={a}", f"other={c}"]) == 10
    out = capsys.readouterr().out
    assert "| E9 | Unverifiable | Contradicted | **no** |" in out and "Where they part:" in out
    assert "Agreement: 1 of 2" in out


def test_eval_agree_never_reads_the_answer_key():
    source = (ROOT / "scripts" / "eval_agree.py").read_text()
    assert "cases.yaml" not in source and "load_cases" not in source
