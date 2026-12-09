"""Tests that close gaps found by mutation testing the watch scripts (QA review, 2026-12-05).

Each test names what would go wrong if the line it guards were changed. The comment
above each test gives the ids of the mutations it kills. Expected values are written by
hand, not computed by the code under test.

Covers scripts/watch_common.py, scripts/watch_fetch.py, scripts/mini_jsonschema.py,
scripts/watch_map.py, scripts/ism_diff.py, and in scripts/rules_diff.py the functions
flatten, diff_releases, compare, render, fetch, latest_tag, pin_problems, pin_release
and show (plus four older checks on its command line and is_empty).

No network: every fetch goes through the fake opener `Web` below, and `gh` through a
fake `run`. Nothing is written outside pytest's tmp_path: every release folder, pins
file, diff folder, state file and inbox is created there.
"""

import datetime
import hashlib
import json
import re
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from schemas.registry import SourceRegistry
from scripts import ism_diff as im
from scripts import rules_diff as rd
from scripts import watch_common as wc
from scripts import watch_fetch as wf
from scripts import watch_map as wm
from scripts.mini_jsonschema import same, validate

HOSTS = ["www.fedramp.gov", "github.com", "www.cyber.gov.au", "raw.githubusercontent.com"]
NOW = datetime.datetime(2026, 12, 5, 11, 47, tzinfo=datetime.timezone.utc)
STAMP = "2026-12-05T11:47:00Z"
DAY = datetime.date(2026, 12, 5)
FEED_URL = "https://www.fedramp.gov/notices/rss.xml"
PAGE_URL = "https://www.cyber.gov.au/ism/oscal"


# ---------------------------------------------------------------- helpers


class Reply:
    """A fake HTTP reply, read like a stream."""

    def __init__(self, body=b"", status=200, headers=None):
        self.body, self.status, self.headers = body, status, headers or {}
        self.position = 0

    def read(self, limit=None):
        end = len(self.body) if limit is None else self.position + limit
        piece = self.body[self.position:end]
        self.position += len(piece)
        return piece


class Web:
    """A fake network: url -> Reply, an exception to raise, or a list of those to use
    one after another. An address it does not know is a 404. Records every request."""

    def __init__(self, pages):
        self.pages = pages
        self.requests = []

    def __call__(self, request, timeout):
        self.requests.append(request)
        assert request.get_method() == "GET"
        url = request.full_url
        if url not in self.pages:
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        answer = self.pages[url]
        if isinstance(answer, list):
            answer = answer.pop(0)
        if isinstance(answer, Exception):
            raise answer
        answer.position = 0
        return answer

    def urls(self) -> list:
        return [request.full_url for request in self.requests]


def no_sleep(seconds):
    pass


def http_error(url: str, code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(url, code, "EXAMPLE", {}, None)


def rss(*items: str) -> bytes:
    return ('<?xml version="1.0"?><rss version="2.0"><channel><title>EXAMPLE</title>'
            + "".join(items) + "</channel></rss>").encode()


def rss_item(guid: str, title: str = "EXAMPLE item") -> str:
    return f"<item><title>{title}</title><guid>{guid}</guid><link>https://www.fedramp.gov/{guid}</link></item>"


def atom(*entries: str) -> bytes:
    return ('<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><title>EXAMPLE</title>'
            + "".join(entries) + "</feed>").encode()


def feeds_yaml(folder: Path, text: str) -> Path:
    path = folder / "feeds.yaml"
    path.write_text(text)
    return path


class Done:
    """What a finished `gh` command looks like to the caller."""

    def __init__(self, returncode=0, stdout=b""):
        self.returncode, self.stdout = returncode, stdout


def gh(answer, returncode: int = 0):
    """A fake `run` for the gh step: every command gets the same answer."""
    def run(command, **kwargs):
        return Done(returncode, json.dumps(answer).encode())
    return run


GH_ENTRIES = [{"repo": "EXAMPLE/rules", "kinds": ["issues"]}]


def issue(number: int, updated: str) -> dict:
    return {"html_url": f"https://github.com/EXAMPLE/rules/issues/{number}", "updated_at": updated,
            "title": f"EXAMPLE issue {number}", "body": "EXAMPLE body"}


# ---------------------------------------------------------------- scripts/watch_common.py


# mutants WC6, WC59
@pytest.mark.parametrize("key", ["added", "changed"])
def test_a_diff_with_only_added_or_only_changed_records_is_not_empty(key):
    diff = {"added": [], "removed": [], "changed": [], "unchanged": 3}
    assert wc.is_empty(diff) is True
    diff[key] = ["A-1"]
    assert wc.is_empty(diff) is False


# mutant WC30
def test_previous_release_is_the_last_different_release_not_the_first(tmp_path):
    pins = tmp_path / "pins.json"
    for release in ("R1", "R2", "R3"):
        pin = wc.set_pin("example", release, {}, "Jane Doe", pins, today=DAY)
    assert pin["previous_release"] == "R2"
    assert [entry["release"] for entry in pin["history"]] == ["R1", "R2"]


EXAMPLE_TAG = re.compile(r"^R\d+\Z")


def example_order(tag: str) -> int:
    return int(tag[1:])


# mutant WC38
def test_a_link_that_goes_on_after_the_tag_names_no_release():
    item = {"link": "https://github.com/EXAMPLE/rules/releases/tag/R7/assets", "guid": ""}
    assert wc.feed_tags(item, EXAMPLE_TAG) == set()
    assert wc.newest_release([item], EXAMPLE_TAG, example_order) is None


# mutant WC47
def test_whitespace_inside_a_mapping_is_not_a_change():
    assert wc.difference("timeframe", {"note": "within  3\nmonths"}, {"note": "within 3 months"}) is None


# mutant WC50
def test_lists_reordered_inside_a_reordered_list_are_order_only():
    before, after = [["a", "b"], ["c"]], [["c"], ["b", "a"]]
    assert wc.difference("controls", before, after) == {
        "field": "controls", "old": before, "new": after, "order_only": True}


# mutant WC63
def test_an_object_replaced_by_a_plain_value_is_one_change_at_its_own_path():
    assert wc.tree_changes({"a": {"b": 1}}, {"a": "text"}) == [
        {"path": ".a", "change": "changed", "old": {"b": 1}, "new": "text"}]


# mutant WC66
def test_text_of_exactly_the_limit_is_shown_whole():
    assert wc.show("abcde", 5) == "abcde"
    assert wc.show("abcdef", 5) == "abcd\u2026"


# mutant WC69
def test_two_values_that_read_the_same_on_one_line_are_shown_as_they_are():
    assert wc.show_pair("1", 1) == ("1", "1")


# mutant WC72
def test_a_window_that_reaches_the_end_of_the_text_has_no_trailing_ellipsis():
    old, new = "a" * 70 + "X", "a" * 70 + "Y"         # first difference at character 70
    lead = "[first 10 characters are the same] \u2026" + "a" * 60
    assert wc.show_pair(old, new, 61) == (lead + "X", lead + "Y")


# ---------------------------------------------------------------- scripts/watch_fetch.py


# mutant W04
@pytest.mark.parametrize("url", ["https://notgithub.com/x", "https://evil.github.com/x"])
def test_a_host_that_only_ends_in_an_allowed_host_is_refused(url):
    with pytest.raises(wf.HostNotAllowed):
        wf.check_host(url, ["github.com"])


# mutant W07
def test_a_user_name_in_a_url_is_refused_even_if_the_allowlist_spells_it_out():
    with pytest.raises(wf.HostNotAllowed):
        url = "https://user@www.fedramp.gov/x"
        wf.check_host(url, [url.split("//")[1].split("/")[0]])


# mutant W11
def test_a_config_without_a_list_of_allowed_hosts_is_refused(tmp_path):
    path = feeds_yaml(tmp_path, "feeds:\n  - id: x\n    url: https://www.fedramp.gov/feed\n    tier: T3\n")
    with pytest.raises(wf.WatchError, match="allowed_hosts is missing or empty"):
        wf.load_config(path)
    path = feeds_yaml(tmp_path, "allowed_hosts: www.fedramp.gov\n")        # one name, not a list
    with pytest.raises(wf.WatchError, match="allowed_hosts is missing or empty"):
        wf.load_config(path)


# mutants WF02, WF03
def test_a_hash_inside_a_value_or_inside_quotes_does_not_start_a_comment():
    text = ("feeds:\n"
            "  - id: a\n"
            "    url: https://www.example.gov/page#part\n"
            '    title: "Notices # all"\n'
            "    tier: T2   # a real comment\n")
    assert wf.parse_config(text) == {"feeds": [
        {"id": "a", "url": "https://www.example.gov/page#part", "title": "Notices # all", "tier": "T2"}]}


# mutant WF07
@pytest.mark.parametrize("text", [
    "feeds:\n    url: https://www.example.gov/a\n",                    # no list item above it
    "allowed_hosts:\n  - www.example.gov\n    tier: T2\n",           # the item above it is a plain value
])
def test_an_indented_key_that_belongs_to_no_list_item_is_refused(text):
    with pytest.raises(wf.WatchError, match="cannot read"):
        wf.parse_config(text)


# mutant WF04
def test_a_top_level_key_may_hold_its_value_on_the_same_line():
    text = ("pages_to_poll: []\n"
            'contact: "EXAMPLE desk"\n'
            "allowed_hosts:\n"
            "  - www.example.gov\n")
    assert wf.parse_config(text) == {"pages_to_poll": [], "contact": "EXAMPLE desk",
                                     "allowed_hosts": ["www.example.gov"]}


# mutant WF09
def test_a_list_item_that_is_a_url_stays_one_value():
    assert wf.parse_config("seeds:\n  - https://www.example.gov/a\n") == {"seeds": ["https://www.example.gov/a"]}


# mutant WF10
def test_a_feed_without_a_tier_is_refused_when_the_config_is_loaded(tmp_path):
    path = feeds_yaml(tmp_path, "allowed_hosts:\n  - www.fedramp.gov\nfeeds:\n"
                                "  - id: x\n    url: https://www.fedramp.gov/feed\n")
    with pytest.raises(wf.WatchError, match="every feeds entry needs id, url and tier"):
        wf.load_config(path)


# mutant WF11
def test_a_polled_page_off_the_allowlist_is_refused_when_the_config_is_loaded(tmp_path):
    path = feeds_yaml(tmp_path, "allowed_hosts:\n  - www.fedramp.gov\npages_to_poll:\n"
                                "  - id: p\n    url: https://example.com/page\n    tier: T2\n")
    with pytest.raises(wf.HostNotAllowed):
        wf.load_config(path)


# mutant WF20
def test_a_redirect_of_a_request_that_is_not_a_get_is_not_followed():
    handler = wf._AllowlistRedirects(HOSTS)
    request = urllib.request.Request("https://www.fedramp.gov/a", data=b"x", method="POST")
    with pytest.raises(urllib.error.HTTPError):
        handler.redirect_request(request, None, 302, "Found", {}, "https://www.fedramp.gov/b")


# mutant WF25
def test_a_body_of_exactly_the_size_cap_is_accepted(monkeypatch):
    monkeypatch.setattr(wf, "MAX_BYTES", 10)
    net = Web({FEED_URL: Reply(b"0123456789")})
    assert wf.http_get(FEED_URL, HOSTS, open_url=net, sleep=no_sleep)["body"] == b"0123456789"


# mutants WF32, WF33
@pytest.mark.parametrize("code", [500, 429])
def test_a_server_error_or_a_rate_limit_is_tried_again(code):
    net = Web({FEED_URL: [http_error(FEED_URL, code), Reply(b"ok")]})
    assert wf.http_get(FEED_URL, HOSTS, open_url=net, sleep=no_sleep)["body"] == b"ok"
    assert len(net.requests) == 2


# mutants WF36, WF37
def test_the_pause_grows_between_attempts_and_there_is_none_after_the_last():
    pauses = []
    net = Web({FEED_URL: [TimeoutError("timed out")] * 3})
    with pytest.raises(wf.WatchError):
        wf.http_get(FEED_URL, HOSTS, open_url=net, sleep=pauses.append)
    assert len(net.requests) == 3
    assert pauses == [1.0, 2.0]


# mutant WF39
def test_an_opening_tag_inside_a_dropped_script_does_not_drop_the_text_after_it():
    assert wf.strip_html("<script>a <style>b</script> c </style> d") == "c d"


# mutants WF46, WF47
def test_atom_link_is_the_alternate_one_or_failing_that_the_first():
    feed = atom(
        '<entry><id>tag:a</id><title>A</title><link rel="self" href="https://example.gov/self"/>'
        '<link href="https://example.gov/a"/></entry>',
        '<entry><id>tag:b</id><title>B</title><link rel="enclosure" href="https://example.gov/b.pdf"/></entry>')
    assert [item["link"] for item in wf.parse_feed(feed)] == ["https://example.gov/a", "https://example.gov/b.pdf"]


# mutants WF49, WF50
def test_atom_entry_without_id_or_updated_falls_back_to_link_and_published():
    feed = atom('<entry><title>C</title><link href="https://example.gov/c"/>'
                "<published>2026-12-02T00:00:00Z</published></entry>")
    assert wf.parse_feed(feed) == [{"title": "C", "link": "https://example.gov/c",
                                    "published": "2026-12-02T00:00:00Z", "guid": "https://example.gov/c",
                                    "summary": ""}]


# mutant WF52
def test_an_item_with_neither_id_nor_link_is_left_out():
    feed = rss("<item><title>nothing to tell it by</title></item>",
               "<item><title>ok</title><link>https://www.fedramp.gov/1</link></item>")
    assert [item["guid"] for item in wf.parse_feed(feed)] == ["https://www.fedramp.gov/1"]


# mutant WF54
def test_a_state_file_from_before_the_gh_step_gets_an_empty_gh_section(tmp_path):
    path = tmp_path / "state.json"
    path.write_text('{"feeds": {}, "pages": {}}')
    assert wf.load_state(path) == {"feeds": {}, "pages": {}, "gh": {}, "last_run": None}


# mutant WF60
def test_the_same_item_twice_in_one_run_is_written_to_the_inbox_once(tmp_path):
    item = {"feed": "notices", "tier": "T3", "title": "t", "link": "l", "published": "p", "guid": "g1",
            "summary": "s"}
    path = wf.write_inbox([item, dict(item)], DAY, tmp_path)
    assert path == tmp_path / "2026-12-05.json"
    assert json.loads(path.read_text()) == [item]


def feed_entry() -> dict:
    return {"id": "notices", "url": FEED_URL, "tier": "T3"}


# mutant WF63
def test_an_id_listed_twice_in_one_feed_is_reported_once():
    state = {"feeds": {}}
    net = Web({FEED_URL: Reply(rss(rss_item("g1"), rss_item("g1")))})
    new = wf.poll_feed(feed_entry(), state, HOSTS, open_url=net, sleep=no_sleep)
    assert [item["guid"] for item in new] == ["g1"]
    assert state["feeds"]["notices"]["seen"] == ["g1"]


# mutant WF64
def test_when_the_seen_list_is_full_the_oldest_id_is_forgotten_not_the_newest(monkeypatch):
    monkeypatch.setattr(wf, "MAX_SEEN", 2)
    state = {"feeds": {"notices": {"seen": ["g1", "g2"]}}}
    net = Web({FEED_URL: Reply(rss(rss_item("g3"), rss_item("g2")))})
    new = wf.poll_feed(feed_entry(), state, HOSTS, open_url=net, sleep=no_sleep)
    assert [item["guid"] for item in new] == ["g3"]
    assert state["feeds"]["notices"]["seen"] == ["g2", "g3"]


def page_entry() -> dict:
    return {"id": "ism-index", "url": PAGE_URL, "tier": "T2"}


# mutant WF66
def test_a_page_that_answers_not_modified_is_not_reported_as_changed():
    state = {"pages": {"ism-index": {"etag": '"p1"', "hash": "sha256:00"}}}
    net = Web({PAGE_URL: http_error(PAGE_URL, 304)})
    assert wf.poll_page(page_entry(), state, HOSTS, STAMP, open_url=net, sleep=no_sleep) == []
    assert state["pages"]["ism-index"] == {"etag": '"p1"', "hash": "sha256:00"}


# mutant WF68
def test_a_page_s_validators_are_stored_and_sent_the_next_time():
    state = {"pages": {}}
    net = Web({PAGE_URL: Reply(b"<p>v1</p>", headers={"ETag": '"p1"',
                                                      "Last-Modified": "Fri, 04 Dec 2026 12:00:00 GMT"})})
    assert wf.poll_page(page_entry(), state, HOSTS, STAMP, open_url=net, sleep=no_sleep) == []
    record = state["pages"]["ism-index"]
    assert (record["etag"], record["last_modified"]) == ('"p1"', "Fri, 04 Dec 2026 12:00:00 GMT")
    wf.poll_page(page_entry(), state, HOSTS, STAMP, open_url=net, sleep=no_sleep)
    sent = {name.lower(): value for name, value in net.requests[1].header_items()}
    assert sent["if-none-match"] == '"p1"'
    assert sent["if-modified-since"] == "Fri, 04 Dec 2026 12:00:00 GMT"


# mutant WF74
def test_the_output_of_a_gh_command_that_failed_is_not_read():
    state = {"gh": {}}
    run = gh([issue(7, "2026-12-04T10:00:00Z")], returncode=1)
    assert wf.poll_gh(GH_ENTRIES, state, STAMP, run=run) == []
    assert state["gh"]["EXAMPLE/rules"] == {"seen": []}


# mutant WF75
def test_a_gh_answer_that_is_not_a_list_of_issues_does_not_move_the_since_mark():
    state = {"gh": {}}
    assert wf.poll_gh(GH_ENTRIES, state, STAMP, run=gh({"message": "Not Found"})) == []
    assert state["gh"]["EXAMPLE/rules"] == {"seen": []}


# mutant WF80
def test_when_the_gh_seen_list_is_full_the_oldest_id_is_forgotten(monkeypatch):
    monkeypatch.setattr(wf, "MAX_SEEN", 2)
    state = {"gh": {"EXAMPLE/rules": {"seen": ["a", "b"]}}}
    new = wf.poll_gh(GH_ENTRIES, state, STAMP, run=gh([issue(7, "2026-12-04T10:00:00Z")]))
    assert len(new) == 1
    assert state["gh"]["EXAMPLE/rules"]["seen"] == [
        "b", "https://github.com/EXAMPLE/rules/issues/7@2026-12-04T10:00:00Z"]


# mutant WF81
def test_an_issue_that_was_updated_again_is_reported_again():
    state = {"gh": {}}
    first = wf.poll_gh(GH_ENTRIES, state, STAMP, run=gh([issue(7, "2026-12-04T10:00:00Z")]))
    same_again = wf.poll_gh(GH_ENTRIES, state, STAMP, run=gh([issue(7, "2026-12-04T10:00:00Z")]))
    updated = wf.poll_gh(GH_ENTRIES, state, STAMP, run=gh([issue(7, "2026-12-05T09:00:00Z")]))
    assert [item["guid"] for item in first] == ["https://github.com/EXAMPLE/rules/issues/7@2026-12-04T10:00:00Z"]
    assert same_again == []
    assert [item["published"] for item in updated] == ["2026-12-05T09:00:00Z"]


# mutant WF86
def test_check_reads_a_feed_as_a_feed_and_a_page_as_a_page():
    feed = rss(rss_item("g1"))
    config = {"allowed_hosts": HOSTS, "feeds": [feed_entry()], "pages_to_poll": [page_entry()]}
    net = Web({FEED_URL: Reply(feed), PAGE_URL: Reply(b"<html>hi</html>")})
    assert wf.check_urls(config, open_url=net, sleep=no_sleep) == [
        {"id": "notices", "url": FEED_URL, "ok": True, "detail": f"{len(feed)} bytes, 1 items"},
        {"id": "ism-index", "url": PAGE_URL, "ok": True, "detail": "15 bytes"}]


def cli(tmp_path: Path) -> list:
    config = feeds_yaml(tmp_path, "allowed_hosts:\n  - www.fedramp.gov\nfeeds:\n"
                                  "  - id: notices\n    url: https://www.fedramp.gov/notices/rss.xml\n    tier: T3\n")
    return ["--config", str(config), "--state", str(tmp_path / "state.json"),
            "--inbox", str(tmp_path / "inbox"), "--no-gh"]


# mutant WF87
def test_check_exits_1_when_a_url_does_not_answer_and_0_when_all_do(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    net = Web({})                                        # every address is a 404, which is not retried
    monkeypatch.setattr(wf, "_default_open", lambda hosts: net)
    assert wf.main(cli(tmp_path) + ["--check"]) == 1
    assert capsys.readouterr().out.splitlines()[1].startswith("FAIL notices")   # line 0 names the feeds file
    net.pages[FEED_URL] = Reply(rss(rss_item("g1")))
    assert wf.main(cli(tmp_path) + ["--check"]) == 0
    assert capsys.readouterr().out.splitlines()[1].startswith("ok   notices")
    assert not (tmp_path / "state.json").exists() and not (tmp_path / "inbox").exists()


# mutant WF93
def test_a_state_file_that_cannot_be_read_stops_the_run_with_exit_1(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    net = Web({FEED_URL: Reply(rss(rss_item("g1")))})
    monkeypatch.setattr(wf, "_default_open", lambda hosts: net)
    (tmp_path / "state.json").write_text("{not json")
    assert wf.main(cli(tmp_path)) == 1
    assert "cannot read state" in capsys.readouterr().err
    assert net.requests == [] and (tmp_path / "state.json").read_text() == "{not json"


# ---------------------------------------------------------------- scripts/mini_jsonschema.py


def problems(instance, schema) -> list:
    return validate(instance, schema)[0]


# mutants MJ03, MJ04
def test_a_whole_float_is_an_integer_and_a_fraction_is_not():
    assert problems(1.0, {"type": "integer"}) == []
    assert problems(1.5, {"type": "integer"}) == ["$: expected integer, found float"]


# mutant MJ05
def test_true_is_not_a_number():
    assert problems(True, {"type": "number"}) == ["$: expected number, found bool"]


# mutant MJ06
def test_a_type_name_json_schema_does_not_have_matches_nothing():
    assert problems("x", {"type": "text"}) == ["$: expected text, found str"]


# mutants MJ10, MJ11
def test_a_list_or_object_does_not_equal_a_longer_one_that_starts_the_same():
    assert same([1], [1, 2]) is False
    assert same({"a": 1}, {"a": 1, "b": 2}) is False
    assert problems([1], {"const": [1, 2]}) == ["$: expected [1, 2]"]
    assert problems({"a": 1}, {"enum": [{"a": 1, "b": 2}]}) == ["$: {'a': 1} is not one of the allowed values"]


# mutant MJ21
def test_a_pointer_escape_for_a_tilde_followed_by_1_is_not_read_as_a_slash():
    schema = {"$defs": {"~1": {"type": "string"}, "/": {"type": "integer"}}, "$ref": "#/$defs/~01"}
    assert problems("x", schema) == []
    assert problems(1, schema) == ["$: expected string, found int"]


# mutant MJ22
def test_a_reference_can_point_at_an_entry_of_a_list():
    schema = {"$defs": {"choices": [{"type": "string"}, {"type": "integer"}]}, "$ref": "#/$defs/choices/1"}
    assert validate(1, schema) == ([], [])
    assert problems("x", schema) == ["$: expected integer, found str"]


# mutants MJ25, MJ26
def test_no_more_than_200_problems_are_listed():
    assert len(problems(["x"] * 250, {"items": {"type": "integer"}})) == 200
    assert len(problems([float("nan")] * 250, {})) == 200


# mutant MJ35
def test_the_same_reference_used_twice_on_equal_values_is_not_a_loop():
    schema = {"$defs": {"n": {"type": "integer"}}, "items": {"$ref": "#/$defs/n"}}
    assert validate([7, 7], schema) == ([], [])


# mutant MJ36
def test_a_list_of_types_is_met_by_any_one_of_them():
    schema = {"type": ["string", "null"]}
    assert problems(None, schema) == [] and problems("x", schema) == []
    assert problems(1, schema) == ["$: expected string or null, found int"]


# mutant MJ37
def test_a_value_of_the_wrong_type_is_reported_once_not_once_per_keyword():
    assert problems(5, {"type": "string", "enum": ["a"], "const": "a"}) == ["$: expected string, found int"]


# mutants MJ41, MJ42, MJ43, MJ44, MJ45, MJ46, MJ47, MJ49
@pytest.mark.parametrize("instance, schema, expected", [
    ("abc", {"maxLength": 3}, []),
    (3, {"minimum": 3}, []),
    (3, {"maximum": 3}, []),
    (3, {"exclusiveMinimum": 3}, ["$: not above 3"]),
    (3, {"exclusiveMaximum": 3}, ["$: not below 3"]),
    ({"a": 1}, {"minProperties": 1}, []),
    ({"a": 1}, {"maxProperties": 1}, []),
    ([1], {"maxItems": 1}, []),
])
def test_a_value_exactly_on_a_bound(instance, schema, expected):
    assert problems(instance, schema) == expected


# mutant MJ50
def test_minimum_does_not_apply_to_true():
    assert problems(True, {"minimum": 2}) == []


# mutant MJ55
def test_an_empty_additional_properties_schema_allows_any_extra_property():
    assert problems({"x": 1}, {"properties": {}, "additionalProperties": {}}) == []


# mutant MJ61
def test_unique_items_false_allows_repeats():
    assert problems([1, 1], {"uniqueItems": False}) == []
    assert problems([1, 1], {"uniqueItems": True}) == ["$: items are not unique"]


# ---------------------------------------------------------------- scripts/watch_map.py


def source(identifier: str, url: str, **more) -> dict:
    return {"id": identifier, "title": "EXAMPLE source", "tier": "T2", "url": url, "topics": ["example"],
            "doc_version": "EXAMPLE v1", "last_verified": "2026-12-05", **more}


def small_registry(*entries: dict) -> SourceRegistry:
    return SourceRegistry.model_validate({"generated": "2026-12-05", "entries": list(entries)})


REGISTRY = small_registry(
    source("src-a", "https://www.example.gov/a"),
    source("src-a-deep", "https://www.example.gov/a/deep"),
    source("src-b", "https://www.example.gov/b", other_urls=["https://mirror.example.gov/b"]),
    source("example-repo", "https://www.example.gov/rules", other_urls=["https://github.com/EXAMPLE/rules"]),
    source("fedramp-cr26", "https://www.example.gov/cr26"),
    source("fedramp-marketplace", "https://www.example.gov/marketplace"),
    source("asd-irap", "https://www.example.gov/irap"),
    source("nist-800-53", "https://www.example.gov/800-53"),
)


def guess(title: str, summary: str = "", feed: str = "unknown", registry=REGISTRY) -> list:
    return wm.suggest({"feed": feed, "title": title, "summary": summary}, {}, registry)


# mutant WM03
def test_an_id_the_registry_does_not_hold_is_never_suggested():
    without = small_registry(source("src-a", "https://www.example.gov/a"))
    assert guess("Marketplace listing changes", registry=without) == []


# mutants WM11, WM17, WM20
def test_wording_in_the_title_or_only_in_the_summary_points_at_its_entry():
    assert guess("Marketplace listing changes") == ["fedramp-marketplace"]
    assert guess("Weekly update", "The marketplace listing changed.") == ["fedramp-marketplace"]
    assert guess("IRAP assessor guidance updated") == ["asd-irap"]


# mutant WM06
def test_baselines_in_the_plural_points_at_nist_800_53():
    assert guess("Updated baselines published") == ["nist-800-53"]


# mutant WM10
def test_issues_of_a_repository_point_at_the_entry_that_lists_it_under_other_urls():
    assert guess("Question about wording", feed="gh-issues:EXAMPLE/rules") == ["example-repo"]


# mutants WM23, WM24
@pytest.mark.parametrize("feed", ["fedramp-rules-releases", "fedramp-rules-tags"])
def test_a_rules_release_feed_points_at_the_rules_entry_whatever_the_title_says(feed):
    assert guess("v33 published", feed=feed) == ["fedramp-cr26"]


# mutant WM27
def test_polled_pages_carry_their_registry_id_like_feeds():
    config = {"feeds": [{"id": "f", "registry_id": "r1"}], "pages_to_poll": [{"id": "p", "registry_id": "r2"}]}
    assert wm.feed_registry_ids(config) == {"f": "r1", "p": "r2"}


def no_cases(folder: Path) -> Path:
    path = folder / "cases.yaml"
    path.write_text("cases: []\n")
    return path


# mutant WM34
def test_a_folder_named_watch_is_not_searched(tmp_path):
    for name in ("costs", "watch"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "A.yaml").write_text("lines:\n  - id: L01\n    anchor: src-a\n")
    result = wm.impact(["src-a"], REGISTRY, no_cases(tmp_path), folder=tmp_path)
    assert result["cost_lines"] == [{"path": "costs/A.yaml", "line": "L01", "anchor": "src-a"}]


# mutant WM37
def test_an_id_at_the_end_of_a_longer_name_is_not_a_mention(tmp_path):
    path = tmp_path / "cases.yaml"
    path.write_text("cases:\n"
                    "  - id: 1\n    kind: fact-check\n    claim: per src-a the date moved\n"
                    "  - id: 2\n    kind: fact-check\n    claim: per other-src-a the date moved\n")
    assert [case["case"] for case in wm.impact(["src-a"], REGISTRY, path)["eval_cases"]] == [1]


# mutant WM45
def test_an_eval_cases_file_without_a_list_of_cases_is_an_error(tmp_path):
    path = tmp_path / "cases.yaml"
    path.write_text("cases: nope\n")
    with pytest.raises(ValueError, match="has no `cases` list"):
        wm.impact(["src-a"], REGISTRY, path)


def report_in(folder: Path, *verdicts) -> None:
    (folder / "factcheck.json").write_text(json.dumps({"decision_id": "d1", "verdicts": list(verdicts)}))


# mutants WM46, WM47
def test_a_verdict_without_a_source_is_matched_by_address_to_the_deepest_entry(tmp_path):
    report_in(tmp_path,
              {"claim_id": "C1", "verdict": "Supported", "url": "https://www.example.gov/a/deep/page"},
              {"claim_id": "C2", "verdict": "Supported", "url": "https://mirror.example.gov/b/page"})
    result = wm.impact(["src-a", "src-a-deep", "src-b"], REGISTRY, no_cases(tmp_path), folder=tmp_path)
    assert [(v["claim_id"], v["registry_id"], v["matched_by"]) for v in result["verdicts"]] == [
        ("C1", "src-a-deep", "url"), ("C2", "src-b", "url")]


# mutant WM51
def test_a_yaml_file_that_holds_a_list_is_not_read_as_a_cost_model(tmp_path):
    (tmp_path / "list.yaml").write_text("- id: L09\n  anchor: src-a\n")
    assert wm.impact(["src-a"], REGISTRY, no_cases(tmp_path), folder=tmp_path)["cost_lines"] == []


# mutant WM52
def test_a_file_with_a_decision_id_but_no_options_is_not_a_decision_record(tmp_path):
    (tmp_path / "notes.yaml").write_text("decision_id: d1\nanchor: src-a\n")
    result = wm.impact(["src-a"], REGISTRY, no_cases(tmp_path), folder=tmp_path)
    assert result["decision_records_in_folder"] == []
    assert result["cost_lines"] == [{"path": "notes.yaml", "line": None, "anchor": "src-a"}]


# mutant WM58
def test_a_verdict_that_is_not_an_object_is_passed_over(tmp_path):
    report_in(tmp_path, "not a verdict", {"claim_id": "C1", "verdict": "Supported", "source_id": "src-a"})
    result = wm.impact(["src-a"], REGISTRY, no_cases(tmp_path), folder=tmp_path)
    assert [v["claim_id"] for v in result["verdicts"]] == ["C1"]


# mutant WM65
def test_a_folder_without_registry_ids_or_suggest_is_a_wrong_command_line(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit) as stopped:
        wm.main(["--folder", str(tmp_path)])
    assert stopped.value.code == 2
    assert "give --registry-ids or --suggest" in capsys.readouterr().err


# mutants WM74, WM75
def test_an_unknown_id_and_a_missing_cases_file_are_both_said(tmp_path):
    missing = tmp_path / "missing.yaml"
    result = wm.impact(["src-a", "nope"], REGISTRY, missing)
    assert result["not_read"] == [{"path": str(missing), "reason": "the eval cases file does not exist"}]
    assert "Not in the registry: nope" in wm.render(result).splitlines()


# ---------------------------------------------------------------- scripts/ism_diff.py

V1, V2 = "v2099.03.1", "v2099.06.2"
PROTECTED_PROFILE = "ISM_PROTECTED-baseline-resolved-profile_catalog.json"
SECRET_PROFILE = "ISM_SECRET-baseline-resolved-profile_catalog.json"


def sha(body: bytes) -> str:
    return "sha256:" + hashlib.sha256(body).hexdigest()


def prop(name: str, value: str) -> dict:
    return {"name": name, "ns": im.ISM_NS, "value": value}


def control(identifier: str, statement: str = "EXAMPLE statement.", codes=("P",), revision: str = "1",
            updated: str = "Mar-99", title: str | None = None) -> dict:
    return {"id": identifier, "class": "ISM-control", "title": title or f"Control: {identifier}",
            "props": [prop("revision", revision), prop("updated", updated),
                      *[prop("applicability", code) for code in codes]],
            "parts": [{"id": f"{identifier}_smt", "name": "statement", "prose": statement}]}


def group(title: str, *controls: dict, groups=()) -> dict:
    out = {"title": title}
    if controls:
        out["controls"] = list(controls)
    if groups:
        out["groups"] = list(groups)
    return out


def catalog(version: str, *groups) -> dict:
    return {"catalog": {"uuid": "EXAMPLE", "metadata": {"title": "EXAMPLE catalog", "version": version[1:]},
                        "groups": list(groups)}}


def ism_file(releases: Path, version: str, doc: dict, name: str = im.CATALOG, mirror: bool = False) -> bytes:
    base = releases / version / "mirror" if mirror else releases / version
    base.mkdir(parents=True, exist_ok=True)
    body = json.dumps(doc).encode()
    (base / name).write_bytes(body)
    return body


def two_ism_releases(releases: Path, new_mirror: bool = False) -> Path:
    """V1 holds ism-9001 and ism-9004; V2 holds ism-9001 with other words and ism-9005."""
    ism_file(releases, V1, catalog(V1, group("Guideline A", control("ism-9001", "EXAMPLE: old."),
                                             control("ism-9004"))))
    ism_file(releases, V2, catalog(V2, group("Guideline A", control("ism-9001", "EXAMPLE: new."),
                                             control("ism-9005"))), mirror=new_mirror)
    return releases


def official(version: str, name: str = im.CATALOG) -> str:
    return f"https://www.cyber.gov.au/ism/oscal/{version}/artifacts/{name}"


def ism_cli(monkeypatch, tmp_path: Path, **fakes) -> list:
    """The first arguments for im.main, with the named functions of the module replaced so
    that no command reaches the network or the project's own watch folder."""
    monkeypatch.chdir(tmp_path)
    for name, fake in fakes.items():
        monkeypatch.setattr(im, name, fake)
    return ["--config", str(feeds_yaml(tmp_path, "allowed_hosts:\n  - www.cyber.gov.au\n"))]


def ism_diff_cli(monkeypatch, tmp_path: Path, releases: Path) -> list:
    compare, write = im.compare, im.write
    return ism_cli(monkeypatch, tmp_path, compare=lambda old, new: compare(old, new, releases),
                   write=lambda result: write(result, tmp_path / "diffs"))


# mutant I04
def test_one_side_read_from_the_mirror_makes_the_comparison_detection_only(tmp_path):
    result = im.compare(V1, V2, two_ism_releases(tmp_path, new_mirror=True))
    assert (result["old"]["source"], result["new"]["source"]) == ("cyber.gov.au", "mirror")
    assert result["authoritative"] is False
    assert "> **MIRROR COPY. Detection only.**" in im.render(result)


# mutant I07
def test_show_refuses_a_catalog_whose_bytes_are_not_the_pinned_ones(tmp_path):
    body = json.dumps(catalog(V1, group("Guideline A", control("ism-9001")))).encode()
    net = Web({official(V1): Reply(body)})
    pins = tmp_path / "pins.json"

    def shown(pinned_sha: str) -> dict:
        pins.write_text(json.dumps({"ism": {"release": V1, "pinned_on": "2026-12-01",
                                            "files": {"ISM_catalog.json": pinned_sha}}}))
        return im.show("ISM-9001", HOSTS, tmp_path, pins, open_url=net, sleep=no_sleep, now=NOW)

    moved = shown(sha(b"the bytes that were pinned"))
    assert moved["usable"] is False and "no longer match the pin" in moved["reason"]
    same_bytes = shown(sha(body))
    assert same_bytes["usable"] is True
    assert same_bytes["cite_as"] == "ISM-9001, ISM v2099.03.1, applicability PROTECTED only (P), checked 2026-12-05"


# mutant I09
def test_added_and_removed_controls_sit_under_their_own_headings(tmp_path):
    text = im.render(im.compare(V1, V2, two_ism_releases(tmp_path)))
    assert (text.index("### Added (1)") < text.index("| ISM-9005 |")
            < text.index("### Removed (1)") < text.index("| ISM-9004 |"))


# mutants I12, IS119
@pytest.mark.parametrize("found, code", [
    ({}, 0),
    ({"mismatches": ["ISM_catalog.json"]}, 1),
    ({"rejected": ["ISM_catalog.json"]}, 1),
])
def test_fetch_exits_1_on_a_mirror_mismatch_or_a_rejected_file(monkeypatch, tmp_path, capsys, found, code):
    manifest = {"version": V1, "files": {}, "authoritative_files": ["ISM_catalog.json"],
                "mirror_files": ["ISM_catalog.json"], "mismatches": [], "rejected": [], "changed_on_disk": []}
    manifest.update(found)
    args = ism_cli(monkeypatch, tmp_path, fetch=lambda version, hosts, mirror=False: manifest)
    assert im.main(args + ["fetch", V1, "--mirror"]) == code


# mutant I13
def test_a_profile_from_the_mirror_is_not_mixed_into_a_cyber_gov_au_catalog(tmp_path):
    doc = catalog(V1, group("Guideline A", control("ism-9001")))
    ism_file(tmp_path, V1, doc)
    ism_file(tmp_path, V1, doc, name=PROTECTED_PROFILE, mirror=True)
    release = im.load_release(V1, tmp_path)
    assert (release["source"], release["baselines_loaded"]) == ("cyber.gov.au", [])


# mutant I19
def test_the_report_names_a_baseline_that_disagrees_with_the_props(tmp_path):
    ism_file(tmp_path, V1, catalog(V1, group("Guideline A", control("ism-9001"), control("ism-9002"))))
    ism_file(tmp_path, V1, catalog(V1, group("Guideline A", control("ism-9001"))), name=PROTECTED_PROFILE)
    text = im.render(im.compare(V1, V1, tmp_path))
    assert ("- **v2099.03.1: baseline PROTECTED disagrees with the `P` props** "
            "(1 controls in the profile, 2 by prop).") in text.splitlines()
    assert "every resolved profile catalog holds exactly" not in text


# mutant I20
def test_the_diff_command_says_when_a_mirror_copy_was_used(monkeypatch, tmp_path, capsys):
    args = ism_diff_cli(monkeypatch, tmp_path, two_ism_releases(tmp_path / "ism", new_mirror=True))
    assert im.main(args + ["diff", V1, V2]) == 10
    assert "MIRROR COPY used: detection only, not citable, not pinnable" in capsys.readouterr().out


# mutant I22
def test_the_ism_pin_command_needs_approved_by(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit) as stopped:
        im.main(["pin", V1])
    assert stopped.value.code == 2


# mutants I26, IS66, IS67
@pytest.mark.parametrize("change, kind", [
    ({"codes": ("P", "S")}, "applicability"),
    ({"title": "Control: renamed"}, "statement"),
    ({"updated": "Jun-99"}, "revision"),
])
def test_a_change_of_one_field_of_a_control_is_counted_under_its_kind(tmp_path, change, kind):
    ism_file(tmp_path, V1, catalog(V1, group("Guideline A", control("ism-9001"))))
    ism_file(tmp_path, V2, catalog(V2, group("Guideline A", control("ism-9001", **change))))
    result = im.compare(V1, V2, tmp_path)
    assert [row["kinds"] for row in result["diff"]["changed"]] == [[kind]]


# mutant IS03
def test_an_applicability_code_this_script_does_not_know_is_kept():
    flat = im.flatten(catalog(V1, group("Guideline A", control("ism-9001", codes=("XX", "P")))))
    assert flat["ism-9001"]["applicability"] == ["P", "XX"]


# mutant IS17
def test_a_control_two_groups_deep_has_a_guideline_and_a_section():
    doc = catalog(V1, group("Guideline A", groups=[group("Section B", control("ism-9001"))]))
    record = im.flatten(doc)["ism-9001"]
    assert (record["guideline"], record["section"], record["topic"]) == ("Guideline A", "Section B", None)


# mutant IS22
def test_a_group_that_is_not_an_object_is_reported_and_the_rest_is_read():
    walked = im.walk(catalog(V1, "not a group", group("Guideline A", control("ism-9001"))))
    assert walked["problems"] == ["a group that is not a JSON object under the catalog"]
    assert sorted(walked["controls"]) == ["ism-9001"]


# mutant IS28
def test_a_file_without_a_catalog_is_an_ism_error():
    with pytest.raises(im.IsmError, match="not an OSCAL catalog"):
        im.walk({"metadata": {"version": "2099.03.1"}})


# mutant IS29
def test_controls_directly_under_the_catalog_are_read():
    flat = im.flatten({"catalog": {"metadata": {"version": "2099.03.1"}, "controls": [control("ism-9009")]}})
    assert sorted(flat) == ["ism-9009"] and flat["ism-9009"]["guideline"] is None


# mutant IS56
def test_a_file_that_fails_after_the_first_does_not_stop_the_remaining_downloads(tmp_path):
    body = json.dumps(catalog(V1, group("Guideline A", control("ism-9001")))).encode()
    names = ["ISM_catalog.json", PROTECTED_PROFILE, SECRET_PROFILE]
    net = Web({official(V1, names[0]): Reply(body), official(V1, names[2]): Reply(body)})   # the second is a 404
    manifest = im.fetch(V1, HOSTS, tmp_path, names=names, open_url=net, sleep=no_sleep, now=NOW)
    assert manifest["authoritative_files"] == [SECRET_PROFILE, "ISM_catalog.json"]
    assert (tmp_path / V1 / SECRET_PROFILE).read_bytes() == body


# mutant IS58
def test_a_mirror_file_on_disk_that_is_not_a_catalog_is_set_aside_and_listed(tmp_path):
    body = ism_file(tmp_path, V1, catalog(V1, group("Guideline A", control("ism-9001"))))
    (tmp_path / V1 / "mirror").mkdir()
    (tmp_path / V1 / "mirror" / "ISM_catalog.json").write_text("<html>error page</html>")
    mirror_url = "https://raw.githubusercontent.com/AustralianCyberSecurityCentre/ism-oscal/v2099.03.1/ISM_catalog.json"
    manifest = im.fetch(V1, HOSTS, tmp_path, mirror=True, names=["ISM_catalog.json"],
                        open_url=Web({mirror_url: Reply(body)}), sleep=no_sleep, now=NOW)
    assert manifest["rejected"] == ["mirror/ISM_catalog.json"]
    assert (tmp_path / V1 / "mirror" / "ISM_catalog.json.rejected").read_text() == "<html>error page</html>"
    assert manifest["files"]["ISM_catalog.json"]["hashes_match"] is True


# mutant IS64
def test_baselines_are_not_compared_when_the_two_sides_loaded_different_profiles(tmp_path):
    for version, profiles in ((V1, [PROTECTED_PROFILE]), (V2, [PROTECTED_PROFILE, SECRET_PROFILE])):
        doc = catalog(version, group("Guideline A", control("ism-9001", codes=("P", "S"))))
        for name in ["ISM_catalog.json", *profiles]:
            ism_file(tmp_path, version, doc, name=name)
    diff = im.compare(V1, V2, tmp_path)["diff"]
    assert diff["changed"] == [] and diff["baselines_compared"] == []


NOTHING = {"added": [], "removed": [], "changed": []}


# mutant IS75
def test_an_ism_diff_with_only_changed_controls_is_not_empty():
    assert im.is_empty(NOTHING) is True
    assert im.is_empty({**NOTHING, "changed": [{"id": "ism-9001"}]}) is False


# mutants IS79, IS80
def test_a_group_text_change_or_a_catalog_level_change_alone_is_a_difference():
    assert im.is_different({"diff": NOTHING, "groups": NOTHING, "catalog_changes": []}) is False
    assert im.is_different({"diff": NOTHING, "groups": {**NOTHING, "changed": [{"group": "Guideline A"}]},
                            "catalog_changes": []}) is True
    assert im.is_different({"diff": NOTHING, "groups": NOTHING,
                            "catalog_changes": [{"path": ".catalog.metadata.title"}]}) is True


# mutants IS84, IS85
def test_the_report_claims_matching_hashes_and_consistent_profiles_only_when_they_were_compared(tmp_path):
    ism_file(tmp_path, V1, catalog(V1, group("Guideline A", control("ism-9001"))))
    manifest = {"version": V1, "files": {}, "authoritative_files": ["ISM_catalog.json"], "mirror_files": [],
                "mismatches": []}
    (tmp_path / V1 / "manifest.json").write_text(json.dumps(manifest))
    text = im.render(im.compare(V1, V1, tmp_path))
    assert "have the same hashes" not in text
    assert "every resolved profile catalog holds exactly" not in text
    manifest["mirror_files"] = ["ISM_catalog.json"]
    (tmp_path / V1 / "manifest.json").write_text(json.dumps(manifest))
    assert ("- Mirror and cyber.gov.au copies of v2099.03.1 have the same hashes."
            in im.render(im.compare(V1, V1, tmp_path)).splitlines())


# mutant IS89
def test_a_changed_control_is_listed_once_under_its_own_guideline(tmp_path):
    for version, words in ((V1, "EXAMPLE: old."), (V2, "EXAMPLE: new.")):
        ism_file(tmp_path, version, catalog(version, group("Guideline A", control("ism-9001", words)),
                                            group("Guideline B", control("ism-9002", words))))
    text = im.render(im.compare(V1, V2, tmp_path))
    assert text.count("### Changed (1)") == 2
    assert text.count("| ISM-9001 | statement |") == 1 and text.count("| ISM-9002 | statement |") == 1
    assert text.index("## Guideline A") < text.index("| ISM-9001 |") < text.index("## Guideline B")


def fetched_ism(releases: Path) -> Path:
    """A releases folder holding V1 as `fetch` records it when cyber.gov.au serves it."""
    body = json.dumps(catalog(V1, group("Guideline A", control("ism-9001")))).encode()
    im.fetch(V1, HOSTS, releases, names=["ISM_catalog.json"], open_url=Web({official(V1): Reply(body)}),
             sleep=no_sleep, now=NOW)
    return releases


# mutant IS98
def test_a_manifest_written_for_another_release_stops_an_ism_pin(tmp_path):
    releases = fetched_ism(tmp_path / "ism")
    assert im.pin_problems(V1, releases, tmp_path / "diffs")[0] == []
    path = releases / V1 / "manifest.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "version": V2}))
    assert im.pin_problems(V1, releases, tmp_path / "diffs")[0] == [
        "manifest.json in the folder for v2099.03.1 is for release v2099.06.2"]


# mutant IS111
def test_show_stops_before_any_request_when_the_ism_pin_has_no_file_hashes(tmp_path):
    pins = tmp_path / "pins.json"
    pins.write_text(json.dumps({"ism": {"release": V1}}))
    net = Web({})
    found = im.show("ISM-9001", HOSTS, tmp_path, pins, open_url=net, sleep=no_sleep, now=NOW)
    assert found["usable"] is False and "no file hashes" in found["reason"]
    assert net.requests == []


# mutant IS117
@pytest.mark.parametrize("pin, code", [(None, 10), ({"release": V1}, 10), ({"release": V2}, 0)])
def test_ism_latest_exits_10_unless_the_newest_release_is_the_pinned_one(monkeypatch, tmp_path, capsys, pin, code):
    args = ism_cli(monkeypatch, tmp_path,
                   latest_version=lambda hosts: {"version": V2, "updated": "2099-06-02T00:00:00Z"})
    monkeypatch.setattr(wc, "pinned", lambda kind, path=None: pin)
    assert im.main(args + ["latest"]) == code


# mutant IS118
@pytest.mark.parametrize("usable, code", [(False, 1), (True, 0)])
def test_ism_show_exits_1_when_the_control_cannot_be_cited(monkeypatch, tmp_path, capsys, usable, code):
    args = ism_cli(monkeypatch, tmp_path, show=lambda identifier, hosts: {"usable": usable, "reason": "EXAMPLE"})
    assert im.main(args + ["show", "ISM-9001"]) == code


# ---------------------------------------------------------------- scripts/rules_diff.py

T1, T2 = "CR99.v01", "CR99.v02"
DATA, SCHEMA = "fedramp-consolidated-rules.json", "fedramp-consolidated-rules.schema.json"
LAUNCH = {"date": "2099-01-05", "comment": "EXAMPLE launch."}


def rule(statement: str, **more) -> dict:
    return {"name": "EXAMPLE rule", "statement": statement, "force": "MUST", **more}


def rules_doc(version: str, rules: dict, **top) -> dict:
    return {"info": {"version": version, "last_updated": "2099-01-05", "meta": {"baseline": "CR99"}},
            "FRR": {"EXA": {"info": {"name": "EXAMPLE process"}, "data": {"all": {"CSO": rules}}}}, **top}


def rules_file(releases: Path, tag: str, doc: dict, schema: dict | None = None) -> bytes:
    (releases / tag).mkdir(parents=True, exist_ok=True)
    body = json.dumps(doc).encode()
    (releases / tag / DATA).write_bytes(body)
    if schema is not None:
        (releases / tag / SCHEMA).write_text(json.dumps(schema))
    return body


def rules_pair(releases: Path, old_rules: dict, new_rules: dict) -> Path:
    rules_file(releases, T1, rules_doc("01", old_rules))
    rules_file(releases, T2, rules_doc("02", new_rules))
    return releases


def raw_url(tag: str, path: str = DATA) -> str:
    return f"https://raw.githubusercontent.com/FedRAMP/rules/{tag}/{path}"


def rules_web(tag: str, body: bytes, schema: dict) -> Web:
    return Web({raw_url(tag): Reply(body), raw_url(tag, "schemas/" + SCHEMA): Reply(json.dumps(schema).encode())})


def fetched_rules(releases: Path) -> Path:
    """A releases folder holding T1 as `fetch` records it, checked against a schema it passes."""
    body = json.dumps(rules_doc("01", {"EXA-KEP": rule("EXAMPLE: keep.")})).encode()
    rd.fetch(T1, HOSTS, releases, open_url=rules_web(T1, body, {"type": "object", "required": ["info"]}),
             sleep=no_sleep, now=NOW)
    return releases


def rules_cli(monkeypatch, tmp_path: Path, **fakes) -> list:
    monkeypatch.chdir(tmp_path)
    for name, fake in fakes.items():
        monkeypatch.setattr(rd, name, fake)
    return ["--config", str(feeds_yaml(tmp_path, "allowed_hosts:\n  - raw.githubusercontent.com\n"))]


# mutant RD01
def test_added_and_removed_rules_sit_under_their_own_headings(tmp_path):
    releases = rules_pair(tmp_path, {"EXA-KEP": rule("EXAMPLE: keep."), "EXA-REM": rule("EXAMPLE: removed later.")},
                          {"EXA-KEP": rule("EXAMPLE: keep."), "EXA-ADD": rule("EXAMPLE: added.")})
    text = rd.render(rd.compare(T1, T2, releases))
    assert (text.index("### Added (1)") < text.index("| `EXA-ADD` |")
            < text.index("### Removed (1)") < text.index("| `EXA-REM` |"))


# mutant RD04
def test_the_rules_pin_command_needs_approved_by(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit) as stopped:
        rd.main(["pin", T1])
    assert stopped.value.code == 2


# mutant RD07
def test_sections_with_only_a_changed_record_are_not_empty():
    quiet = {"added": [], "removed": [], "changed": []}
    assert rd.is_empty({"rules": quiet, "definitions": quiet}) is True
    assert rd.is_empty({"rules": {**quiet, "changed": [{"id": "EXA-CHG"}]}, "definitions": quiet}) is False


def with_schemas(releases: Path, old_schema, new_schema) -> Path:
    rules_file(releases, T1, rules_doc("01", {"EXA-KEP": rule("EXAMPLE: keep.")}), old_schema)
    rules_file(releases, T2, rules_doc("02", {"EXA-KEP": rule("EXAMPLE: keep.")}), new_schema)
    return releases


# mutants RD20, RD62
def test_schema_changed_is_true_only_when_both_schema_files_exist_and_differ(tmp_path):
    one, other = {"type": "object"}, {"type": "object", "required": ["info"]}
    assert rd.compare(T1, T2, with_schemas(tmp_path / "same", one, one))["schema_changed"] is False
    assert rd.compare(T1, T2, with_schemas(tmp_path / "differ", one, other))["schema_changed"] is True
    assert rd.compare(T1, T2, with_schemas(tmp_path / "one-missing", one, None))["schema_changed"] is None


# mutant RD09
def test_the_report_says_when_the_schema_itself_changed(tmp_path):
    one, other = {"type": "object"}, {"type": "object", "required": ["info"]}
    marker = "- **The schema itself changed between these releases.**"
    assert marker in rd.render(rd.compare(T1, T2, with_schemas(tmp_path / "differ", one, other)))
    assert marker not in rd.render(rd.compare(T1, T2, with_schemas(tmp_path / "same", one, one)))


# mutant RD10
def test_the_report_warns_when_a_tag_served_other_bytes_later(tmp_path):
    releases = rules_pair(tmp_path, {"EXA-KEP": rule("EXAMPLE: keep.")}, {"EXA-KEP": rule("EXAMPLE: keep.")})
    (releases / T2 / "manifest.json").write_text(json.dumps({
        "tag": T2, "files": {}, "bytes_changed_at_tag": [{"file": DATA, "was": "sha256:aa", "now": "sha256:bb"}]}))
    lines = rd.render(rd.compare(T1, T2, releases)).splitlines()
    assert ("- **Warning: the bytes served for tag `CR99.v02` changed after the first download.** "
            "See manifest.json in the release folder.") in lines
    assert not any("CR99.v01` changed after" in line for line in lines)


# mutant RD12
@pytest.mark.parametrize("found, code", [([], 0), (["$: missing required property 'KSI'"], 1)])
def test_the_fetch_command_exits_1_when_the_release_fails_its_schema(monkeypatch, tmp_path, capsys, found, code):
    manifest = {"files": {DATA: {"sha256": "sha256:00"}}, "bytes_changed_at_tag": [],
                "schema_check": {"checked": True, "problems": found, "unchecked": []}}
    args = rules_cli(monkeypatch, tmp_path, fetch=lambda tag, hosts, refresh=False: manifest)
    assert rd.main(args + ["fetch", T2]) == code


# mutant RD44
def test_effective_dates_of_both_the_20x_and_the_rev5_bucket_are_records(tmp_path):
    doc = rules_doc("01", {})
    doc["FRR"]["EXA"]["info"].update({"20x": {"effective": {"date": "2099-01-05"}},
                                      "rev5": {"effective": {"date": "2099-07-01"}}})
    scopes = rd.flatten(doc)["scopes"]
    assert sorted(scopes) == ["FRR.EXA.20x.effective", "FRR.EXA.rev5.effective"]
    assert scopes["FRR.EXA.rev5.effective"] == {"path": ".FRR.EXA.info.rev5.effective",
                                                "effective": {"date": "2099-07-01"}}


# mutant RD54
def test_changed_fields_are_listed_in_the_set_order_then_the_rest_by_name():
    old = rules_doc("01", {"EXA-CHG": rule("EXAMPLE: old.", aaa=1)})
    new = rules_doc("02", {"EXA-CHG": rule("EXAMPLE: new.", force="SHOULD", aaa=2)})
    row = rd.diff_releases(old, new)["rules"]["changed"][0]
    assert [change["field"] for change in row["changes"]] == ["statement", "force", "aaa"]


# mutant RD60
def test_counts_say_how_many_records_each_release_holds():
    old = rules_doc("01", {"EXA-A": rule("a"), "EXA-B": rule("b")})
    new = rules_doc("02", {"EXA-A": rule("a"), "EXA-B": rule("b"), "EXA-C": rule("c")})
    assert rd.diff_releases(old, new)["rules"]["counts"] == {"old": 2, "new": 3}


# mutant RD64
def test_an_identifier_that_appears_twice_in_the_old_release_is_an_error_of_the_comparison(tmp_path):
    old = rules_doc("01", {"EXA-DUP": rule("EXAMPLE: first.")})
    old["FRR"]["EXA"]["data"]["all"]["TRC"] = {"EXA-DUP": rule("EXAMPLE: second.")}
    rules_file(tmp_path, T1, old)
    rules_file(tmp_path, T2, rules_doc("02", {"EXA-DUP": rule("EXAMPLE: first.")}))
    assert rd.compare(T1, T2, tmp_path)["errors"] == [
        'release CR99.v01: the identifier `EXA-DUP` appears twice, at .FRR.EXA.data.all.CSO["EXA-DUP"] '
        'and at .FRR.EXA.data.all.TRC["EXA-DUP"]; only the second was compared']


# mutants RD65, RD67
def test_each_side_of_a_comparison_carries_its_own_hash_and_its_own_schema_check(tmp_path):
    needs_ksi = {"type": "object", "required": ["KSI"]}
    old_body = rules_file(tmp_path, T1, rules_doc("01", {"EXA-KEP": rule("EXAMPLE: keep.")}), needs_ksi)
    new_body = rules_file(tmp_path, T2, rules_doc("02", {"EXA-KEP": rule("EXAMPLE: keep.")}, KSI={}), needs_ksi)
    result = rd.compare(T1, T2, tmp_path)
    assert (result["old"]["sha256"], result["new"]["sha256"]) == (sha(old_body), sha(new_body))
    assert result["old"]["schema_check"]["problems"] == ["$: missing required property 'KSI'"]
    assert result["new"]["schema_check"]["problems"] == []


# mutants RD73, RD75
def test_each_change_is_listed_once_under_its_own_heading(tmp_path):
    releases = rules_pair(
        tmp_path,
        {"EXA-CHG": rule("EXAMPLE: old.", updated=[LAUNCH]), "EXA-LOG": rule("EXAMPLE: same.", updated=[LAUNCH])},
        {"EXA-CHG": rule("EXAMPLE: new.", force="SHOULD",
                         updated=[LAUNCH, {"date": "2099-02-01", "comment": "EXAMPLE reworded."}]),
         "EXA-LOG": rule("EXAMPLE: same.", updated=[LAUNCH, {"date": "2099-02-01", "comment": "EXAMPLE typo."}])})
    text = rd.render(rd.compare(T1, T2, releases))
    assert "### Changed changelog entries only (1)" in text
    assert "| `EXA-LOG` | 2099-02-01: EXAMPLE typo. |" in text.splitlines()
    assert text.count("| `EXA-CHG` | statement |") == 1 and text.count("| `EXA-CHG` | force |") == 1
    assert (text.index("### Changed statement text (1)") < text.index("| `EXA-CHG` | statement |")
            < text.index("### Changed force or class treatment (1)") < text.index("| `EXA-CHG` | force |"))


# mutant RD79
def test_refresh_downloads_again_a_file_that_is_no_longer_on_disk(tmp_path):
    body = json.dumps(rules_doc("01", {"EXA-KEP": rule("EXAMPLE: keep.")})).encode()
    net = rules_web(T1, body, {"type": "object"})
    rd.fetch(T1, HOSTS, tmp_path, open_url=net, sleep=no_sleep, now=NOW)
    (tmp_path / T1 / DATA).unlink()
    manifest = rd.fetch(T1, HOSTS, tmp_path, refresh=True, open_url=net, sleep=no_sleep, now=NOW)
    assert (tmp_path / T1 / DATA).read_bytes() == body
    assert manifest["files"][DATA]["sha256"] == sha(body) and manifest["bytes_changed_at_tag"] == []


def edit_manifest(releases: Path, change) -> None:
    path = releases / T1 / "manifest.json"
    manifest = json.loads(path.read_text())
    change(manifest)
    path.write_text(json.dumps(manifest))


# mutants RD92, RD93
def test_a_manifest_for_another_release_or_without_the_data_file_stops_a_rules_pin(tmp_path):
    releases = fetched_rules(tmp_path / "fedramp-rules")
    assert rd.pin_problems(T1, releases, tmp_path / "diffs")[0] == []
    edit_manifest(releases, lambda manifest: manifest.update(tag=T2))
    assert rd.pin_problems(T1, releases, tmp_path / "diffs")[0] == [
        "manifest.json in the folder for CR99.v01 is for release CR99.v02"]
    edit_manifest(releases, lambda manifest: (manifest.update(tag=T1), manifest["files"].pop(DATA)))
    assert rd.pin_problems(T1, releases, tmp_path / "diffs")[0] == [
        "manifest.json for CR99.v01 has no entry for fedramp-consolidated-rules.json"]


# mutant RD96
def test_a_diff_of_two_other_releases_is_not_counted_as_a_reviewed_diff_of_this_one(tmp_path):
    releases, diffs = fetched_rules(tmp_path / "fedramp-rules"), tmp_path / "diffs"
    diffs.mkdir()
    (diffs / "CR98.v01__CR98.v02.json").write_text(json.dumps({
        "old": {"tag": "CR98.v01", "sha256": "sha256:aa"}, "new": {"tag": "CR98.v02", "sha256": "sha256:bb"}}))
    problems_found, checks = rd.pin_problems(T1, releases, diffs)
    assert problems_found == [] and checks["diffs_matched"] == []


# mutant RD101
def test_the_schema_override_is_not_recorded_when_the_schema_was_in_fact_checked(tmp_path):
    releases = fetched_rules(tmp_path / "fedramp-rules")
    pin = rd.pin_release(T1, "Jane Doe", releases, tmp_path / "pins.json", tmp_path / "diffs",
                         accept_unchecked_schema=True)
    assert pin["release"] == "CR99.v01" and pin["overrides"] == []
    assert pin["checks"]["schema"] == {"checked": True, "problems": 0, "keywords_not_enforced": []}


# mutant RD104
def test_show_stops_before_any_request_when_the_rules_pin_has_no_file_hashes(tmp_path):
    pins = tmp_path / "pins.json"
    pins.write_text(json.dumps({"fedramp_rules": {"release": T1}}))
    net = Web({})
    found = rd.show("EXA-KEP", HOSTS, tmp_path, pins, open_url=net, sleep=no_sleep, now=NOW)
    assert found["usable"] is False and "no file hashes" in found["reason"]
    assert net.requests == []


# mutant RD106
def test_show_still_cites_the_record_when_the_feed_lists_no_release(tmp_path):
    body = json.dumps(rules_doc("01", {"EXA-KEP": rule("EXAMPLE: keep.")})).encode()
    pins = tmp_path / "pins.json"
    pins.write_text(json.dumps({"fedramp_rules": {"release": T1, "pinned_on": "2026-12-01",
                                                  "files": {DATA: sha(body)}}}))
    net = Web({raw_url(T1): Reply(body), "https://github.com/FedRAMP/rules/releases.atom": Reply(atom())})
    found = rd.show("EXA-KEP", HOSTS, tmp_path, pins, open_url=net, sleep=no_sleep, now=NOW)
    assert found["usable"] is True and found["text"] == "EXAMPLE: keep."
    assert found["cite_as"] == 'EXA-KEP, .FRR.EXA.data.all.CSO["EXA-KEP"], release CR99.v01, checked 2026-12-05'
    assert found["newer_release"] is None
    assert found["newer_release_unknown"] == "the releases feed lists no dated release"
