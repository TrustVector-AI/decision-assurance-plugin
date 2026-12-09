"""Review 0.4, Regulatory Watch: one test per finding, written before its fix.

No network: every request goes to a fake `open_url`, and every `gh` call to a fake
`run`. Nothing here reads a person's state folder.
"""

import datetime
import errno
import http.client
import io
import json
import os
import plistlib
import re
import shutil
import subprocess
import time
import urllib.error
from pathlib import Path

import pytest

from scripts import ism_diff as im
from scripts import rules_diff as rd
from scripts import watch_common as wc
from scripts import watch_fetch as wf
import test_ism_diff as ism_t
import test_rules_diff as rules_t
import test_rules_lookup as lookup_t
from test_watch_fetch import Reply, Web, fresh_state, no_sleep

ROOT = Path(__file__).resolve().parent.parent
LAUNCHD = ROOT / "watch" / "launchd"
NOTICES = "https://www.fedramp.gov/notices/rss.xml"
HOSTS = ["www.fedramp.gov"]
NOW = "2026-12-09T05:00:00Z"


# --- finding 1: "pinned baseline" only when the complete rules are the pinned bytes ----------


def pin_the_complete_rules(tmp_path, document=None) -> None:
    served = json.dumps(document or lookup_t.complete()).encode()
    (tmp_path / "pins.json").write_text(json.dumps(
        {rd.PIN_KIND: {"release": lookup_t.TAG, "files": {rd.DATA_FILE: wc.sha256_bytes(served)}}}))


def reworded() -> dict:
    """The complete rules with the same release label and one MUST turned into MAY."""
    doc = lookup_t.complete()
    rule = doc["FRR"]["EXA"]["data"]["all"]["CSO"]["EXA-CSO-LST"]
    rule["statement"] = rule["statement"].replace("MUST", "MAY")
    return doc


def test_lookup_refuses_complete_rules_whose_bytes_are_not_the_pinned_ones(tmp_path):
    pin_the_complete_rules(tmp_path)
    same = lookup_t.look("EXA-CSO-LST", tmp_path)
    assert same["usable"] is True and same["basis"] == rd.PINNED_BASIS
    changed = lookup_t.look("EXA-CSO-LST", tmp_path, lookup_t.web(lookup_t.site({rd.DATA_FILE: reworded()})))
    assert changed["usable"] is False and "basis" not in changed and "text" not in changed
    assert f"{rd.DATA_FILE} as served now is not the file that was pinned" in changed["reason"]
    assert "the user must review" in changed["reason"]


def test_lookup_compares_the_complete_rules_it_falls_back_to_from_a_profile(tmp_path):
    pin_the_complete_rules(tmp_path)
    # EXA-CSO-VAR is not in the 20x Class A profile, so the complete rules are read for it.
    net = lookup_t.web(lookup_t.site({rd.DATA_FILE: reworded()}))
    found = lookup_t.look("EXA-CSO-VAR", tmp_path, net, cert_type="20x", cls="a")
    assert found["usable"] is False and "is not the file that was pinned" in found["reason"]


def test_term_refuses_complete_rules_whose_bytes_are_not_the_pinned_ones(tmp_path):
    pin_the_complete_rules(tmp_path)

    def term(net):
        return rd.term("Provider", lookup_t.HOSTS, pins=tmp_path / "pins.json", open_url=net, sleep=no_sleep,
                       now=lookup_t.NOW)

    assert term(lookup_t.web())["usable"] is True
    changed = term(lookup_t.web(lookup_t.site({rd.DATA_FILE: reworded()})))
    assert changed["usable"] is False and "is_defined" not in changed
    assert f"{rd.DATA_FILE} as served now is not the file that was pinned" in changed["reason"]


def test_a_pin_without_a_hash_for_the_complete_rules_says_the_bytes_were_not_compared(tmp_path):
    (tmp_path / "pins.json").write_text(json.dumps({rd.PIN_KIND: {"release": lookup_t.TAG}}))
    found = lookup_t.look("EXA-CSO-LST", tmp_path)
    assert found["usable"] is True
    assert any(f"records no hash for {rd.DATA_FILE}" in note for note in found["notes"])
    found = rd.term("Provider", lookup_t.HOSTS, pins=tmp_path / "pins.json", open_url=lookup_t.web(),
                    sleep=no_sleep, now=lookup_t.NOW)
    assert found["usable"] is True
    assert any(f"records no hash for {rd.DATA_FILE}" in note for note in found["notes"])


# --- finding 2: the ISM mirror comparison cannot be dropped by fetching again ----------------


def test_a_fetch_without_mirror_keeps_the_mirror_entries_and_the_recorded_mismatch(tmp_path):
    first = im.fetch(ism_t.NEW, ism_t.HOSTS, tmp_path, mirror=True, open_url=ism_t.net(tamper=im.CATALOG),
                     sleep=no_sleep)
    assert first["mismatches"] == [im.CATALOG]
    again = im.fetch(ism_t.NEW, ism_t.HOSTS, tmp_path, open_url=ism_t.net(official_ok=False), sleep=no_sleep)
    assert again["mismatches"] == [im.CATALOG]
    assert again["files"][im.CATALOG]["mirror"] == first["files"][im.CATALOG]["mirror"]
    assert again["mirror_files"] == first["mirror_files"]
    with pytest.raises(im.IsmError, match="differ"):
        im.pin_release(ism_t.NEW, "Jane Doe", tmp_path, tmp_path / "pins.json")


def test_a_recorded_mismatch_stays_when_one_copy_is_taken_away(tmp_path):
    im.fetch(ism_t.NEW, ism_t.HOSTS, tmp_path, mirror=True, open_url=ism_t.net(tamper=im.CATALOG), sleep=no_sleep)
    (tmp_path / ism_t.NEW / im.CATALOG).unlink()
    again = im.fetch(ism_t.NEW, ism_t.HOSTS, tmp_path, open_url=ism_t.net(official_ok=False), sleep=no_sleep)
    assert "error" in again["files"][im.CATALOG]["authoritative"]
    assert again["mismatches"] == [im.CATALOG]
    with pytest.raises(im.IsmError, match="differ"):
        im.pin_release(ism_t.NEW, "Jane Doe", tmp_path, tmp_path / "pins.json", from_mirror=True)


def test_a_mirror_copy_replaced_on_disk_is_listed_and_blocks_a_pin_from_the_mirror(tmp_path):
    down = ism_t.net(official_ok=False)
    im.fetch(ism_t.NEW, ism_t.HOSTS, tmp_path, mirror=True, open_url=down, sleep=no_sleep)
    copy = tmp_path / ism_t.NEW / "mirror" / im.CATALOG
    edited = json.loads(copy.read_text())
    edited["catalog"]["metadata"]["title"] = "EXAMPLE: edited after the download"
    copy.write_text(json.dumps(edited))
    manifest = im.fetch(ism_t.NEW, ism_t.HOSTS, tmp_path, mirror=True, open_url=down, sleep=no_sleep)
    assert manifest["changed_on_disk"] == ["mirror/" + im.CATALOG]
    with pytest.raises(im.IsmError, match="replaced on disk"):
        im.pin_release(ism_t.NEW, "Jane Doe", tmp_path, tmp_path / "pins.json", from_mirror=True)
    assert not (tmp_path / "pins.json").exists()


def test_a_mirror_copy_this_script_did_not_download_cannot_be_pinned_as_the_mirror(tmp_path):
    shutil.copytree(ism_t.FIXTURES / ism_t.NEW, tmp_path / ism_t.NEW / "mirror")
    web = ism_t.net(official_ok=False)
    manifest = im.fetch(ism_t.NEW, ism_t.HOSTS, tmp_path, mirror=True, open_url=web, sleep=no_sleep)
    assert not [r for r in web.requests if "raw.githubusercontent.com" in r.full_url]
    assert "url" not in manifest["files"][im.CATALOG]["mirror"]
    with pytest.raises(im.IsmError, match="was not downloaded from the mirror by this script"):
        im.pin_release(ism_t.NEW, "Jane Doe", tmp_path, tmp_path / "pins.json", from_mirror=True)
    assert not (tmp_path / "pins.json").exists()


# --- finding 3: both gh calls name github.com -------------------------------------------------


def test_both_gh_commands_are_pinned_to_github_com():
    assert wf.gh_issues_command("FedRAMP/rules")[:6] == ["gh", "api", "--hostname", "github.com", "--method", "GET"]
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        return Finished()

    assert wf.gh_available(run) is True
    assert calls == [["gh", "auth", "status", "--hostname", "github.com"]]


# --- finding 5: a write that fails leaves the old file as it was ------------------------------


@pytest.fixture
def disk_fills_up(monkeypatch):
    """Call it, and from then on every `Path.write_text` writes the first 20
    characters and fails, as a full disk does."""
    real = Path.write_text

    def write_text(self, data, *args, **kwargs):
        real(self, data[:20], *args, **kwargs)
        raise OSError(errno.ENOSPC, "No space left on device")

    return lambda: monkeypatch.setattr(Path, "write_text", write_text)


def no_part_files(folder: Path) -> bool:
    return not [path for path in folder.rglob("*.part")]


def test_a_failed_write_leaves_state_json_as_it_was(tmp_path, disk_fills_up):
    path = tmp_path / "state.json"
    wf.save_state({**fresh_state(), "feeds": {"notices": {"seen": [f"id-{n}" for n in range(50)]}}}, path)
    before = path.read_text()
    disk_fills_up()
    with pytest.raises(OSError):
        wf.save_state(fresh_state(), path)
    assert path.read_text() == before and wf.load_state(path)["feeds"]["notices"]["seen"][0] == "id-0"
    assert no_part_files(tmp_path)


def test_a_failed_write_leaves_the_days_inbox_as_it_was(tmp_path, disk_fills_up):
    day = datetime.date(2026, 12, 9)
    morning = [{"feed": "notices", "guid": f"g{n}", "title": "EXAMPLE morning item"} for n in range(5)]
    path = wf.write_inbox(morning, day, tmp_path)
    disk_fills_up()
    with pytest.raises(OSError):
        wf.write_inbox([{"feed": "notices", "guid": "evening", "title": "EXAMPLE"}], day, tmp_path)
    assert json.loads(path.read_text()) == morning and no_part_files(tmp_path)


def test_a_failed_write_leaves_pins_json_as_it_was(tmp_path, disk_fills_up):
    path = tmp_path / "pins.json"
    wc.set_pin("ism", "v2099.03.1", {"ISM_catalog.json": "sha256:aa"}, "Jane Doe", path=path)
    before = path.read_text()
    disk_fills_up()
    with pytest.raises(OSError):
        wc.set_pin("ism", "v2099.06.2", {"ISM_catalog.json": "sha256:bb"}, "Jane Doe", path=path)
    assert path.read_text() == before and wc.pinned("ism", path)["release"] == "v2099.03.1"
    assert no_part_files(tmp_path)


def test_a_failed_write_leaves_a_rules_manifest_as_it_was(tmp_path, disk_fills_up):
    rd.fetch(rules_t.NEW, rules_t.HOSTS, tmp_path, open_url=rules_t.net(), sleep=no_sleep)
    manifest = tmp_path / rules_t.NEW / "manifest.json"
    before = manifest.read_text()
    disk_fills_up()
    with pytest.raises(OSError):
        rd.fetch(rules_t.NEW, rules_t.HOSTS, tmp_path, refresh=True, open_url=rules_t.net(), sleep=no_sleep)
    assert manifest.read_text() == before and no_part_files(tmp_path)


def test_a_failed_write_leaves_the_manifest_of_related_files_as_it_was(tmp_path, disk_fills_up):
    releases = lookup_t.release_on_disk(tmp_path)
    rd.fetch_related(lookup_t.TAG, lookup_t.HOSTS, releases, open_url=lookup_t.web(), sleep=no_sleep, now=lookup_t.NOW)
    manifest = releases / lookup_t.TAG / "manifest.json"
    before = manifest.read_text()
    disk_fills_up()
    with pytest.raises(OSError):
        rd.fetch_related(lookup_t.TAG, lookup_t.HOSTS, releases, refresh=True, open_url=lookup_t.web(),
                         sleep=no_sleep, now=lookup_t.NOW)
    assert manifest.read_text() == before and "related" in json.loads(before) and no_part_files(tmp_path)


def test_a_failed_write_leaves_an_ism_manifest_as_it_was(tmp_path, disk_fills_up):
    im.fetch(ism_t.NEW, ism_t.HOSTS, tmp_path, open_url=ism_t.net(), sleep=no_sleep)
    manifest = tmp_path / ism_t.NEW / "manifest.json"
    before = manifest.read_text()
    disk_fills_up()
    with pytest.raises(OSError):
        im.fetch(ism_t.NEW, ism_t.HOSTS, tmp_path, open_url=ism_t.net(), sleep=no_sleep)
    assert manifest.read_text() == before and no_part_files(tmp_path)


# --- finding 6: a body shorter than its Content-Length is a failed download -------------------


class FakeSocket:
    def __init__(self, data):
        self.data = data

    def makefile(self, *args, **kwargs):
        return io.BytesIO(self.data)


def real_response(body: bytes, declared: int):
    """An `http.client` response whose headers promise `declared` bytes."""
    raw = b'HTTP/1.1 200 OK\r\nContent-Length: %d\r\nETag: "e"\r\n\r\n' % declared + body
    response = http.client.HTTPResponse(FakeSocket(raw))
    response.begin()
    return response


def test_a_body_cut_off_before_its_content_length_is_not_returned():
    attempts = []

    def cut_off(request, timeout):
        attempts.append(request.full_url)
        return real_response(b"hello", declared=11)

    with pytest.raises(wf.WatchError, match="IncompleteRead"):
        wf.http_get(NOTICES, HOSTS, open_url=cut_off, sleep=no_sleep)
    assert len(attempts) == 1 + wf.RETRIES                 # a cut-off download is tried again

    replies = [real_response(b"hello", declared=11), real_response(b"hello world", declared=11)]
    reply = wf.http_get(NOTICES, HOSTS, open_url=lambda request, timeout: replies.pop(0), sleep=no_sleep)
    assert reply["body"] == b"hello world" and replies == []


def test_a_cut_off_page_is_an_error_and_not_a_changed_page():
    page = {"id": "agents-guide", "url": "https://www.fedramp.gov/2026/sources/", "tier": "T3"}
    whole = b"<html><body>" + b"<p>EXAMPLE rule text</p>" * 20 + b"</body></html>"
    state = fresh_state()
    full = Reply(whole, headers={"Content-Length": str(len(whole)), "ETag": '"p1"'})
    assert wf.poll_page(page, state, HOSTS, NOW, open_url=lambda r, t: full.rewound(), sleep=no_sleep) == []
    recorded = dict(state["pages"]["agents-guide"])
    cut = Reply(whole[:100], headers={"Content-Length": str(len(whole)), "ETag": '"p2"'})
    with pytest.raises(wf.WatchError):
        wf.poll_page(page, state, HOSTS, NOW, open_url=lambda r, t: cut.rewound(), sleep=no_sleep)
    assert state["pages"]["agents-guide"] == recorded      # neither the hash nor the ETag moved


# --- finding 7: a tag that once served other bytes stays on record -----------------------------


def test_bytes_that_changed_at_a_tag_stay_on_record_after_the_tag_serves_the_first_bytes_again(tmp_path):
    rd.fetch(rules_t.NEW, rules_t.HOSTS, tmp_path, open_url=rules_t.net(), sleep=no_sleep)
    other = rules_t.net()
    other.pages[rules_t.raw(rules_t.NEW, rd.DATA_FILE)] = Reply(
        (rules_t.FIXTURES / rules_t.NEW / rd.DATA_FILE).read_bytes() + b"\n")
    once = rd.fetch(rules_t.NEW, rules_t.HOSTS, tmp_path, refresh=True, open_url=other, sleep=no_sleep)
    assert [entry["file"] for entry in once["bytes_changed_at_tag"]] == [rd.DATA_FILE]
    back = rd.fetch(rules_t.NEW, rules_t.HOSTS, tmp_path, refresh=True, open_url=rules_t.net(), sleep=no_sleep)
    assert back["bytes_changed_at_tag"] == once["bytes_changed_at_tag"]
    with pytest.raises(rd.RulesError, match="changed after the first download"):
        rd.pin_release(rules_t.NEW, "Jane Doe", tmp_path, tmp_path / "pins.json", diffs=tmp_path / "diffs")
    # seeing the same other bytes twice is one entry, not two
    rd.fetch(rules_t.NEW, rules_t.HOSTS, tmp_path, refresh=True, open_url=other, sleep=no_sleep)
    twice = rd.fetch(rules_t.NEW, rules_t.HOSTS, tmp_path, refresh=True, open_url=other, sleep=no_sleep)
    assert twice["bytes_changed_at_tag"] == once["bytes_changed_at_tag"]


# --- finding 8: cyber.gov.au is given up on at its first failed attempt -------------------------


def test_cyber_gov_au_is_given_up_on_at_the_first_attempt_that_fails_whichever_file_that_is(tmp_path):
    (tmp_path / ism_t.NEW).mkdir()
    shutil.copy(ism_t.FIXTURES / ism_t.NEW / im.CATALOG, tmp_path / ism_t.NEW / im.CATALOG)    # placed by hand
    web = ism_t.net(official_ok=False)
    manifest = im.fetch(ism_t.NEW, ism_t.HOSTS, tmp_path, open_url=web, sleep=no_sleep)
    asked = [request.full_url for request in web.requests]
    assert len(set(asked)) == 1 and len(asked) == 1 + wf.RETRIES
    errors = [entry["authoritative"].get("error", "") for name, entry in manifest["files"].items() if name != im.CATALOG]
    assert sum("not attempted" in error for error in errors) == len(errors) - 1 == 7


def test_one_missing_file_after_a_good_reply_does_not_stop_the_rest(tmp_path):
    web = ism_t.net()
    missing = im.resolved_name("PROTECTED")
    web.pages[ism_t.official(ism_t.NEW, missing)] = urllib.error.HTTPError(
        ism_t.official(ism_t.NEW, missing), 404, "Not Found", {}, None)
    manifest = im.fetch(ism_t.NEW, ism_t.HOSTS, tmp_path, open_url=web, sleep=no_sleep)
    assert len(manifest["authoritative_files"]) == 8 and missing not in manifest["authoritative_files"]


# --- finding 9: the gh step finishes on a busy repository and reports its failures -------------


class Finished:
    def __init__(self, returncode=0, stdout=b"", stderr=b""):
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr


def issues(page: int, count: int = wf.GH_PER_PAGE) -> bytes:
    return json.dumps([{"html_url": f"https://github.com/EXAMPLE/rules/issues/{page}-{n}", "title": "EXAMPLE",
                        "updated_at": "2026-12-01T00:00:00Z", "body": "EXAMPLE"} for n in range(count)]).encode()


def page_of(command: list) -> int:
    found = re.search(r"&page=(\d+)", command[-1])
    return int(found.group(1)) if found else 1


def test_a_repository_with_more_issues_than_one_run_reads_still_moves_on(tmp_path):
    calls, errors, state = [], [], fresh_state()
    entries = [{"repo": "EXAMPLE/rules", "kinds": ["issues"]}]

    def busy(command, **kwargs):
        calls.append(command)
        return Finished(stdout=issues(page_of(command)) if "since=" not in command[-1] else b"[]")

    new = wf.poll_gh(entries, state, NOW, run=busy, errors=errors)
    limit = wf.GH_PER_PAGE * wf.GH_MAX_PAGES
    assert len(calls) == wf.GH_MAX_PAGES and len(new) == limit
    assert state["gh"]["EXAMPLE/rules"]["since"] == NOW
    assert [error["source"] for error in errors] == ["gh-issues:EXAMPLE/rules"]
    assert f"only the {limit} most recently updated" in errors[0]["error"]
    calls.clear()
    assert wf.poll_gh(entries, state, "2026-12-10T05:00:00Z", run=busy, errors=errors) == []
    assert len(calls) == 1 and f"since={NOW}" in calls[0][-1]      # one call, not twenty, on every later run


def test_a_failed_gh_page_is_reported_as_an_error_of_the_run():
    def run(command, **kwargs):
        if command[:3] == ["gh", "auth", "status"]:
            return Finished()
        if page_of(command) == 1:
            return Finished(stdout=issues(1))
        return Finished(returncode=1, stderr=b"gh: API rate limit exceeded (HTTP 403)")

    state = fresh_state()
    cfg = {"allowed_hosts": HOSTS, "optional_gh": [{"repo": "EXAMPLE/rules", "kinds": ["issues"]}]}
    result = wf.run_watch(cfg, state, datetime.datetime(2026, 12, 9, 5, 0, tzinfo=datetime.timezone.utc), run=run)
    assert len(result["items"]) == wf.GH_PER_PAGE                  # what was read is still reported
    assert [error["source"] for error in result["errors"]] == ["gh-issues:EXAMPLE/rules"]
    assert "page 2" in result["errors"][0]["error"] and "rate limit" in result["errors"][0]["error"]
    assert "since" not in state["gh"]["EXAMPLE/rules"]             # so the next run reads it all again


# --- finding 10: ids still in the feed are never forgotten -------------------------------------


def rss(count: int) -> bytes:
    items = "".join(f"<item><title>EXAMPLE {n}</title><link>https://www.fedramp.gov/n/{n}</link>"
                    f"<guid>g{n}</guid></item>" for n in range(count))
    return f"<rss><channel>{items}</channel></rss>".encode()


def test_a_feed_longer_than_the_seen_list_is_not_reported_again(monkeypatch):
    monkeypatch.setattr(wf, "MAX_SEEN", 5)
    feed = {"id": "notices", "url": NOTICES, "tier": "T3"}
    state = fresh_state()
    state["feeds"]["notices"] = {"seen": [f"gone-{n}" for n in range(10)]}
    reply = Reply(rss(8))

    def poll():
        return wf.poll_feed(feed, state, HOSTS, open_url=lambda r, t: reply.rewound(), sleep=no_sleep)

    assert len(poll()) == 8
    assert poll() == [] and poll() == []
    assert sorted(state["feeds"]["notices"]["seen"]) == sorted(f"g{n}" for n in range(8))   # old ids made room


def test_a_short_feed_keeps_the_most_recent_ids_that_have_left_it(monkeypatch):
    monkeypatch.setattr(wf, "MAX_SEEN", 5)
    feed = {"id": "notices", "url": NOTICES, "tier": "T3"}
    state = fresh_state()
    state["feeds"]["notices"] = {"seen": [f"gone-{n}" for n in range(10)]}
    reply = Reply(rss(2))
    wf.poll_feed(feed, state, HOSTS, open_url=lambda r, t: reply.rewound(), sleep=no_sleep)
    assert state["feeds"]["notices"]["seen"] == ["gone-7", "gone-8", "gone-9", "g0", "g1"]


# --- finding 11: a release with no schema file can be recorded ---------------------------------


def without_schema(status: int = 404) -> Web:
    web = rules_t.net()
    url = rules_t.raw(rules_t.NEW, rd.SCHEMA_FILE)
    web.pages[url] = [urllib.error.HTTPError(url, status, "EXAMPLE", {}, None) for _ in range(1 + wf.RETRIES)]
    return web


def test_a_release_with_no_schema_file_is_recorded_as_not_checked(tmp_path):
    manifest = rd.fetch(rules_t.NEW, rules_t.HOSTS, tmp_path, open_url=without_schema(), sleep=no_sleep)
    assert sorted(manifest["files"]) == [rd.DATA_FILE]
    assert manifest["schema_check"]["checked"] is False
    assert (tmp_path / rules_t.NEW / "manifest.json").is_file()
    with pytest.raises(rd.RulesError, match="was not checked against its schema"):
        rd.pin_release(rules_t.NEW, "Jane Doe", tmp_path, tmp_path / "pins.json", diffs=tmp_path / "diffs")
    pin = rd.pin_release(rules_t.NEW, "Jane Doe", tmp_path, tmp_path / "pins.json", diffs=tmp_path / "diffs",
                         accept_unchecked_schema=True)
    assert pin["overrides"] == ["accept-unchecked-schema: pinned without a schema check"]


def test_a_schema_that_could_not_be_fetched_for_another_reason_is_still_an_error(tmp_path):
    with pytest.raises(wf.WatchError, match="HTTP 503"):
        rd.fetch(rules_t.NEW, rules_t.HOSTS, tmp_path, open_url=without_schema(503), sleep=no_sleep)
    assert not (tmp_path / rules_t.NEW / "manifest.json").exists()


# --- finding 12: the time budget covers the connect and the header lines too -------------------


def test_a_reply_that_does_not_start_within_the_time_budget_is_given_up_on(monkeypatch):
    monkeypatch.setattr(wf, "TOTAL_SECONDS", 0.2)

    def slow_headers(request, timeout):
        time.sleep(1.5)
        return Reply(b"late")

    started = time.monotonic()
    with pytest.raises(wf.WatchError, match="gave up after 0.2 seconds"):
        wf.http_get(NOTICES, HOSTS, open_url=slow_headers, sleep=no_sleep)
    assert time.monotonic() - started < 1.0


# --- finding 13: a run says which feeds file it read -------------------------------------------


def nothing_answers(hosts):
    def open_url(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 404, "Not Found", {}, None)
    return open_url


def test_a_run_names_the_feeds_file_and_says_when_it_is_not_the_plugins_own(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(wf, "_default_open", nothing_answers)
    own = ROOT / "watch" / "feeds.yaml"
    where = ["--state", str(tmp_path / "state.json"), "--inbox", str(tmp_path / "inbox"), "--no-gh"]
    wf.main(["--config", str(own)] + where)
    assert capsys.readouterr().out.splitlines()[0] == f"feeds file: {own}"

    other = tmp_path / "feeds.yaml"
    other.write_text("allowed_hosts:\n  - www.fedramp.gov\nfeeds:\n"
                     f"  - id: notices\n    url: {NOTICES}\n    tier: T3\n")
    for extra in ([], ["--check"]):
        wf.main(["--config", str(other)] + where + extra)
        first = capsys.readouterr().out.splitlines()[0]
        assert first.startswith(f"feeds file: {other} ") and "NOT the plugin's own watch/feeds.yaml" in first

    wf.main(["--config", str(other)] + where + ["--json"])
    printed = json.loads(capsys.readouterr().out)
    assert printed["feeds_file"] == str(other) and printed["feeds_file_is_the_plugins_own"] is False


# --- smaller notes ----------------------------------------------------------------------------


@pytest.mark.parametrize("before, after", [(True, 1), (False, 0), ([1, True], [1, 1]), ({"applicable": True}, {"applicable": 1})])
def test_true_and_1_are_different_values_in_a_diff(before, after):
    change = wc.difference("applicable", before, after)
    assert change is not None and (change["old"], change["new"]) == (before, after)
    assert wc.difference("applicable", before, before) is None
    assert wc.difference("applicable", 1, 1.0) is None          # the same JSON number


def test_true_and_1_show_as_a_change_in_both_diffs():
    assert wc.diff_records({"a": {"f": True}}, {"a": {"f": 1}}, ["f"])["changed"][0]["id"] == "a"
    assert wc.tree_changes({"f": {"g": False}}, {"f": {"g": 0}})[0]["path"] == ".f.g"


def fill_in_command() -> str:
    """The fenced block in the launchd README that writes the plist from the template."""
    blocks = re.findall(r"```bash\n(.*?)```", (LAUNCHD / "README.md").read_text(encoding="utf-8"), re.S)
    found = [block for block in blocks if "regulatory-watch.plist.template" in block]
    assert len(found) == 1 and "launchctl" not in found[0]
    return found[0]


@pytest.mark.parametrize("folder", ["plain", "R&D | plugins <2>", "a--b"])
def test_the_readme_command_fills_in_any_plugin_folder(tmp_path, folder):
    if not (shutil.which("bash") and Path("/usr/bin/python3").exists()):
        pytest.skip("needs bash and /usr/bin/python3")
    root = (tmp_path / folder).resolve()
    (root / "watch" / "launchd").mkdir(parents=True)
    shutil.copy(LAUNCHD / "regulatory-watch.plist.template", root / "watch" / "launchd")
    home = tmp_path / "home"
    (home / "Library" / "LaunchAgents").mkdir(parents=True)
    done = subprocess.run(["bash", "-c", fill_in_command()], cwd=root, capture_output=True, text=True,
                          env={"HOME": str(home), "PATH": os.environ["PATH"], "PYTHONDONTWRITEBYTECODE": "1"})
    assert done.returncode == 0, done.stderr
    written = home / "Library" / "LaunchAgents" / "local.decision-assurance.regulatory-watch.plist"
    plist = plistlib.loads(written.read_bytes())
    assert plist["ProgramArguments"] == ["/usr/bin/python3", f"{root}/scripts/watch_fetch.py"]
    assert plist["WorkingDirectory"] == str(root)
    assert plist["StandardErrorPath"] == f"{root}/watch/logs/watch.err.log"


def test_the_plist_template_describes_what_is_there():
    text = (LAUNCHD / "regulatory-watch.plist.template").read_text(encoding="utf-8")
    comment = re.search(r"<!--(.*?)-->", text, re.S).group(1)
    assert "install.sh" not in comment and not (LAUNCHD / "install.sh").exists()
    assert "__PLUGIN_ROOT__" not in comment                    # a folder name is only filled in as a value
    assert "writes only to the state folder" not in comment and "watch/logs" in comment
