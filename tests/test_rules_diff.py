"""rules_diff: fetch, schema check and diff by identifier, on a two-release EXAMPLE
fixture with one rule added, one removed and one changed. No network."""

import json
import shutil
from pathlib import Path

import pytest

from scripts import rules_diff as rd
from scripts import watch_common as wc
from scripts import watch_fetch as wf
from test_watch_fetch import Reply, Web, no_sleep

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "watch" / "rules"
OLD, NEW = "CR99.v01", "CR99.v02"
HOSTS = ["github.com", "raw.githubusercontent.com"]


@pytest.fixture
def result():
    return rd.compare(OLD, NEW, FIXTURES)


def raw(tag: str, name: str) -> str:
    return f"https://raw.githubusercontent.com/FedRAMP/rules/{tag}/{rd.SOURCES[name]}"


def net(tag: str = NEW) -> Web:
    return Web({raw(tag, name): Reply((FIXTURES / tag / name).read_bytes()) for name in rd.SOURCES})


def test_flatten_gives_each_record_its_citable_path():
    flat = rd.flatten(wc.load_json(FIXTURES / OLD / rd.DATA_FILE))
    assert sorted(flat["rules"]) == ["EXA-CSO-CHG", "EXA-CSO-KEP", "EXA-CSO-REM"]
    assert flat["rules"]["EXA-CSO-CHG"]["path"] == '.FRR.EXA.data.all.CSO["EXA-CSO-CHG"]'
    assert flat["definitions"]["FRD-EXA"]["path"] == '.FRD.data.all["FRD-EXA"]'
    assert flat["indicators"]["KSI-EXA-ONE"]["path"] == '.KSI.EXA.indicators["KSI-EXA-ONE"]'
    assert flat["controls"]["AC-02"]["path"] == '.CTL.AC["AC-02"]'
    assert sorted(flat["scopes"]) == ["FRD.effective", "FRR.EXA.effective", "FRR.EXA.subsets.CSO"]
    assert flat["rules"]["EXA-CSO-CHG"]["timeframe"] == {"timeframe_type": "months", "timeframe_num": 3}


def test_one_added_one_removed_one_changed(result):
    rules = result["sections"]["rules"]
    assert [row["id"] for row in rules["added"]] == ["EXA-CSO-ADD"]
    assert [row["id"] for row in rules["removed"]] == ["EXA-CSO-REM"]
    assert [row["id"] for row in rules["changed"]] == ["EXA-CSO-CHG"]
    assert rules["unchanged"] == 1 and rules["counts"] == {"old": 3, "new": 3}
    for name in ("definitions", "indicators", "controls"):
        body = result["sections"][name]
        assert not (body["added"] or body["removed"] or body["changed"])


def test_changed_rule_carries_identifier_both_tags_and_fedramps_note(result):
    assert (result["old"]["tag"], result["new"]["tag"]) == (OLD, NEW)
    row = result["sections"]["rules"]["changed"][0]
    assert row["categories"] == ["changelog", "class", "other", "statement"]
    by_field = {change["field"]: change for change in row["changes"]}
    assert by_field["statement"]["old"].endswith("SHOULD review the example every 3 months.")
    assert by_field["statement"]["new"].endswith("MUST review the example every month.")
    assert (by_field["force"]["old"], by_field["force"]["new"]) == ("SHOULD", "MUST")
    assert by_field["timeframe"]["new"] == {"timeframe_type": "months", "timeframe_num": 1}
    assert row["new_changelog_entries"] == [
        {"date": "2099-02-01", "comment": "EXAMPLE: raised from SHOULD to MUST and shortened to one month."}
    ]


def test_effective_dates_and_applicability_are_diffed(result):
    changed = {row["id"]: row for row in result["sections"]["scopes"]["changed"]}
    assert sorted(changed) == ["FRR.EXA.effective", "FRR.EXA.subsets.CSO"]
    assert changed["FRR.EXA.effective"]["categories"] == ["effective"]
    grace = changed["FRR.EXA.effective"]["changes"][0]
    assert (grace["old"]["date"]["grace"]["default"], grace["new"]["date"]["grace"]["default"]) == (
        "2099-07-01", "2099-09-01")
    scope = changed["FRR.EXA.subsets.CSO"]["changes"][0]
    assert scope["field"] == "applicability"
    assert (scope["old"]["classes"], scope["new"]["classes"]) == (["B", "C"], ["A", "B", "C"])


def test_report_files_are_named_old__new_and_show_the_change(result, tmp_path):
    md, js = rd.write(result, tmp_path)
    assert (md.name, js.name) == ("CR99.v01__CR99.v02.md", "CR99.v01__CR99.v02.json")
    text = md.read_text()
    assert "# FedRAMP Consolidated Rules: CR99.v01 to CR99.v02" in text
    for needle in ("`EXA-CSO-ADD`", "`EXA-CSO-REM`", "`EXA-CSO-CHG`", "### Changed statement text (1)",
                   "### Changed effective dates (1)", "### Changed applicability (1)",
                   "raised from SHOULD to MUST", "schema keywords not enforced by this checker: format"):
        assert needle in text, needle
    assert json.loads(js.read_text())["sections"]["rules"]["added"][0]["id"] == "EXA-CSO-ADD"
    assert "comparison aid, not a source" in text


def test_identical_releases_have_no_differences():
    result = rd.compare(OLD, OLD, FIXTURES)
    assert rd.is_empty(result["sections"])
    assert "No differences by identifier." in rd.render(result)


def test_fetch_downloads_from_the_tag_and_checks_the_schema(tmp_path):
    web = net()
    manifest = rd.fetch(NEW, HOSTS, tmp_path, open_url=web, sleep=no_sleep)
    assert [request.full_url for request in web.requests] == [raw(NEW, rd.DATA_FILE), raw(NEW, rd.SCHEMA_FILE)]
    assert manifest["label_in_file"] == "CR99.v02" and manifest["last_updated"] == "2099-02-01"
    assert manifest["schema_check"] == {"checked": True, "problems": [], "unchecked": ["format"]}
    assert manifest["files"][rd.DATA_FILE]["sha256"] == wc.sha256_file(FIXTURES / NEW / rd.DATA_FILE)
    # A second call reads the manifest and makes no request.
    assert rd.fetch(NEW, HOSTS, tmp_path, open_url=Web({}), sleep=no_sleep) == manifest


def test_fetch_refuses_a_host_outside_the_allowlist(tmp_path):
    web = net()
    with pytest.raises(wf.HostNotAllowed):
        rd.fetch(NEW, ["github.com"], tmp_path, open_url=web, sleep=no_sleep)
    assert web.requests == [] and not (tmp_path / NEW / rd.DATA_FILE).exists()


def test_schema_failure_is_reported_and_blocks_a_pin(tmp_path):
    shutil.copytree(FIXTURES / NEW, tmp_path / NEW)
    doc = wc.load_json(tmp_path / NEW / rd.DATA_FILE)
    del doc["KSI"]
    (tmp_path / NEW / rd.DATA_FILE).write_text(json.dumps(doc))
    assert rd.check_schema(NEW, tmp_path)["problems"] == ["$: missing required property 'KSI'"]
    with pytest.raises(rd.RulesError, match="fails its own schema"):
        rd.pin_release(NEW, "Jane Doe", tmp_path, tmp_path / "pins.json")
    assert not (tmp_path / "pins.json").exists()


def test_refresh_reports_bytes_that_changed_at_the_same_tag(tmp_path):
    rd.fetch(NEW, HOSTS, tmp_path, open_url=net(), sleep=no_sleep)
    moved = Web({raw(NEW, rd.DATA_FILE): Reply((FIXTURES / OLD / rd.DATA_FILE).read_bytes()),
                 raw(NEW, rd.SCHEMA_FILE): Reply((FIXTURES / NEW / rd.SCHEMA_FILE).read_bytes())})
    manifest = rd.fetch(NEW, HOSTS, tmp_path, refresh=True, open_url=moved, sleep=no_sleep)
    assert [change["file"] for change in manifest["bytes_changed_at_tag"]] == [rd.DATA_FILE]
    # The first download is kept; the new bytes sit beside it.
    assert wc.sha256_file(tmp_path / NEW / rd.DATA_FILE) == wc.sha256_file(FIXTURES / NEW / rd.DATA_FILE)
    assert (tmp_path / NEW / (rd.DATA_FILE + ".refetched")).is_file()
    assert not (tmp_path / NEW / (rd.SCHEMA_FILE + ".refetched")).exists()


def test_latest_skips_the_moving_tag_and_does_not_trust_feed_order():
    def entry(title, updated):
        return (f"<entry><id>tag:github.com,2008:Repository/1/{title}</id><updated>{updated}</updated>"
                f'<link href="https://github.com/FedRAMP/rules/releases/tag/{title}"/><title>{title}</title></entry>')
    feed = ('<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">'
            + entry("2026", "2099-03-01T00:00:00Z") + entry("2026.11.02.01", "2026-11-05T00:00:00Z")
            + entry("CR26.v33", "2026-12-03T13:25:43Z") + "</feed>").encode()
    newest = rd.latest_tag(HOSTS, open_url=Web({rd.FEED: Reply(feed)}), sleep=no_sleep)
    assert newest["tag"] == "CR26.v33" and newest["updated"] == "2026-12-03T13:25:43Z"


def test_only_dated_release_tags_are_accepted():
    for tag in ("2026", "main", "../x", "v1"):
        with pytest.raises(rd.RulesError, match="not a dated release tag"):
            rd.folder(tag)
    assert rd.folder("CR26.v33").name == "CR26.v33" and rd.folder("2026.11.02.01").name == "2026.11.02.01"


def test_pin_is_explicit_and_comparing_never_moves_it(tmp_path):
    pins = tmp_path / "pins.json"
    rd.write(rd.compare(OLD, NEW, FIXTURES), tmp_path / "diffs")
    assert not pins.exists()
    pin = rd.pin_release(OLD, "Jane Doe", FIXTURES, pins)
    assert pin["release"] == OLD and pin["approved_by"] == "Jane Doe"
    assert pin["files"][rd.DATA_FILE] == wc.sha256_file(FIXTURES / OLD / rd.DATA_FILE)
    rd.write(rd.compare(OLD, NEW, FIXTURES), tmp_path / "diffs")
    assert wc.pinned("fedramp_rules", pins)["release"] == OLD


def feed(*tags) -> bytes:
    entries = "".join(
        f"<entry><id>x/{tag}</id><updated>{updated}</updated>"
        f'<link href="https://github.com/FedRAMP/rules/releases/tag/{tag}"/><title>{tag}</title></entry>'
        for tag, updated in tags)
    return ('<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">' + entries + "</feed>").encode()


def test_show_cites_the_pinned_release_from_a_fetch_made_now(tmp_path):
    pins = tmp_path / "pins.json"
    assert rd.show("EXA-CSO-CHG", HOSTS, FIXTURES, pins, open_url=Web({}))["usable"] is False
    rd.pin_release(OLD, "Jane Doe", FIXTURES, pins)
    web = Web({raw(OLD, rd.DATA_FILE): Reply((FIXTURES / OLD / rd.DATA_FILE).read_bytes()),
               rd.FEED: Reply(feed((OLD, "2099-01-05T00:00:00Z"), (NEW, "2099-02-01T00:00:00Z")))})
    found = rd.show("EXA-CSO-CHG", HOSTS, FIXTURES, pins, open_url=web, sleep=no_sleep)
    assert found["usable"] is True and found["release"] == OLD
    assert found["path"] == '.FRR.EXA.data.all.CSO["EXA-CSO-CHG"]'
    assert found["text"].endswith("SHOULD review the example every 3 months.")
    assert found["newer_release"] == NEW and found["note"] == "newer release exists: CR99.v02"
    assert found["cite_as"].startswith('EXA-CSO-CHG, .FRR.EXA.data.all.CSO["EXA-CSO-CHG"], release CR99.v01, checked ')
    assert web.requests[0].full_url == raw(OLD, rd.DATA_FILE)


def test_show_fails_closed_when_the_fetch_fails_or_the_bytes_moved(tmp_path):
    pins = tmp_path / "pins.json"
    rd.pin_release(OLD, "Jane Doe", FIXTURES, pins)
    down = Web({raw(OLD, rd.DATA_FILE): TimeoutError("timed out")})
    found = rd.show("EXA-CSO-CHG", HOSTS, FIXTURES, pins, open_url=down, sleep=no_sleep)
    assert found["usable"] is False and "could not be fetched in this run" in found["reason"]
    moved = Web({raw(OLD, rd.DATA_FILE): Reply((FIXTURES / NEW / rd.DATA_FILE).read_bytes())})
    found = rd.show("EXA-CSO-CHG", HOSTS, FIXTURES, pins, open_url=moved, sleep=no_sleep)
    assert found["usable"] is False and "no longer match the pin" in found["reason"]
    same = Web({raw(OLD, rd.DATA_FILE): Reply((FIXTURES / OLD / rd.DATA_FILE).read_bytes()),
                rd.FEED: Reply(feed((OLD, "2099-01-05T00:00:00Z")))})
    found = rd.show("NOT-A-RUL", HOSTS, FIXTURES, pins, open_url=same, sleep=no_sleep)
    assert found["usable"] is False and found["reason"] == "NOT-A-RUL is not in release CR99.v01"
