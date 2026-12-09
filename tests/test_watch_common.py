"""Pins, downloads and the diff-by-identifier core. No network."""

import datetime
import json

import pytest

from scripts import watch_common as wc
from scripts import watch_fetch as wf
from test_watch_fetch import Reply, Web, no_sleep


def test_diff_by_identifier_added_removed_changed():
    old = {"A-1": {"text": "one", "class": "B"}, "A-2": {"text": "two", "class": "B"},
           "A-3": {"text": "three", "class": "B"}}
    new = {"A-1": {"text": "one", "class": "B"}, "A-2": {"text": "two, revised", "class": "C"},
           "A-4": {"text": "four", "class": "B"}}
    assert wc.diff_records(old, new, ["text", "class"]) == {
        "added": ["A-4"],
        "removed": ["A-3"],
        "changed": [{"id": "A-2", "changes": [
            {"field": "text", "old": "two", "new": "two, revised"},
            {"field": "class", "old": "B", "new": "C"},
        ]}],
        "unchanged": 1,
    }


def test_whitespace_only_differences_are_not_changes():
    old = {"A-1": {"text": "one  two\nthree", "tags": ["x ", "y"]}}
    new = {"A-1": {"text": "one two three", "tags": ["x", "y"]}}
    diff = wc.diff_records(old, new, ["text", "tags"])
    assert wc.is_empty(diff) and diff["unchanged"] == 1


def test_only_named_fields_are_compared():
    diff = wc.diff_records({"A-1": {"text": "x", "noise": 1}}, {"A-1": {"text": "x", "noise": 2}}, ["text"])
    assert wc.is_empty(diff)


def test_show_is_one_line_and_bounded():
    assert wc.show(None) == "(none)"
    assert wc.show("a | b\nc") == "a \\| b c"
    assert wc.show(["PROTECTED", "SECRET"]) == '["PROTECTED", "SECRET"]'
    assert len(wc.show("x" * 1000)) == 300


def test_pin_needs_an_approver_and_remembers_the_previous_release(tmp_path):
    path = tmp_path / "pins.json"
    assert wc.pinned("ism", path) is None
    with pytest.raises(ValueError, match="approved"):
        wc.set_pin("ism", "v1", {}, " ", path)
    assert not path.exists()
    day = datetime.date(2026, 12, 5)
    first = wc.set_pin("ism", "v1", {"catalog.json": "sha256:aa"}, "Jane Doe", path, day)
    assert first == {"release": "v1", "pinned_on": "2026-12-05", "approved_by": "Jane Doe",
                     "files": {"catalog.json": "sha256:aa"}, "previous_release": None,
                     "overrides": [], "checks": {}, "history": []}
    second = wc.set_pin("ism", "v2", {"catalog.json": "sha256:bb"}, "Jane Doe", path, day)
    assert second == {"release": "v2", "pinned_on": "2026-12-05", "approved_by": "Jane Doe",
                      "files": {"catalog.json": "sha256:bb"}, "previous_release": "v1",
                      "overrides": [], "checks": {},
                      "history": [{"release": "v1", "pinned_on": "2026-12-05", "approved_by": "Jane Doe",
                                   "files": {"catalog.json": "sha256:aa"}, "previous_release": None,
                                   "overrides": [], "checks": {}}]}
    assert json.loads(path.read_text())["ism"]["release"] == "v2"
    assert wc.pinned("fedramp_rules", path) is None


def test_pinning_the_same_release_again_keeps_the_real_previous_release_and_the_history(tmp_path):
    path = tmp_path / "pins.json"
    wc.set_pin("ism", "v1", {"c": "sha256:aa"}, "Jane Doe", path, datetime.date(2026, 12, 1))
    wc.set_pin("ism", "v2", {"c": "sha256:bb"}, "Jane Doe", path, datetime.date(2026, 12, 2))
    again = wc.set_pin("ism", "v2", {"c": "sha256:bb"}, "Jo B.", path, datetime.date(2026, 12, 3),
                       overrides=["accept-unchecked-schema: pinned without a schema check"],
                       checks={"diffs_matched": ["v1__v2.json"]})
    assert again["previous_release"] == "v1"                # not "v2"
    assert [(entry["release"], entry["pinned_on"], entry["approved_by"]) for entry in again["history"]] == [
        ("v1", "2026-12-01", "Jane Doe"), ("v2", "2026-12-02", "Jane Doe")]
    assert all("history" not in entry for entry in again["history"])
    assert again["overrides"] == ["accept-unchecked-schema: pinned without a schema check"]
    assert again["checks"] == {"diffs_matched": ["v1__v2.json"]}


@pytest.mark.parametrize("name", ["Claude", "claude code", "the assistant", "AI", "Agent 7", "ASSISTANT",
                                  "Jo (typed by Claude)", "ai-agent", "", "   ", None, 7])
def test_a_pin_is_approved_by_a_person(tmp_path, name):
    path = tmp_path / "pins.json"
    with pytest.raises(ValueError, match="approved by a person|person who approved"):
        wc.set_pin("ism", "v1", {}, name, path)
    assert not path.exists()


@pytest.mark.parametrize("name", ["Jane Doe", "Aidan Clay", "Mai Agentov", "eval fixture", "Dr. Claudette Ainsley", " Jo "])
def test_the_approver_is_recorded_exactly_as_typed(tmp_path, name):
    assert wc.set_pin("ism", "v1", {}, name, tmp_path / "pins.json")["approved_by"] == name


def test_a_pins_file_that_is_not_an_object_is_an_error(tmp_path):
    path = tmp_path / "pins.json"
    path.write_text("[]")
    with pytest.raises(ValueError, match="does not hold a JSON object"):
        wc.pinned("ism", path)


# --- whole-record comparison, order, long values, strict JSON, newest release ---------------


def test_diff_whole_compares_fields_nobody_named():
    old = {"A-1": {"text": "x", "noise": 1, "path": ".a"}}
    new = {"A-1": {"text": "x", "noise": 2, "extra": ["new"], "path": ".b"}}
    assert wc.is_empty(wc.diff_records(old, new, ["text"]))          # the named-fields diff misses it
    assert wc.diff_whole(old, new, first=["text", "noise"], ignore=["path"])["changed"] == [
        {"id": "A-1", "changes": [{"field": "noise", "old": 1, "new": 2},
                                  {"field": "extra", "old": None, "new": ["new"]}]}]
    # nothing ignored: path is compared too, after the named fields, in alphabetical order
    fields = [c["field"] for c in wc.diff_whole(old, new, first=["noise"])["changed"][0]["changes"]]
    assert fields == ["noise", "extra", "path"]


def test_a_reordered_list_is_marked_order_only():
    old = {"A-1": {"tags": ["x", "y"], "nested": {"k": [1, 2, 3]}, "real": ["x", "y"]}}
    new = {"A-1": {"tags": ["y", "x"], "nested": {"k": [3, 1, 2]}, "real": ["x", "z"]}}
    assert wc.diff_records(old, new, ["tags", "nested", "real"])["changed"][0]["changes"] == [
        {"field": "tags", "old": ["x", "y"], "new": ["y", "x"], "order_only": True},
        {"field": "nested", "old": {"k": [1, 2, 3]}, "new": {"k": [3, 1, 2]}, "order_only": True},
        {"field": "real", "old": ["x", "y"], "new": ["x", "z"]},
    ]
    # a repeated entry is not a reordering
    assert "order_only" not in wc.difference("f", ["x", "y"], ["y", "x", "x"])


def test_long_values_that_differ_late_are_shown_around_the_difference():
    old, new = "a" * 400 + "OLD", "a" * 400 + "NEW"
    assert wc.show(old) == wc.show(new) == "a" * 299 + "…"           # the two cells would read the same
    # the first difference is at character 400; the window starts 60 characters before it
    assert wc.show_pair(old, new) == ("[first 340 characters are the same] …" + "a" * 60 + "OLD",
                                      "[first 340 characters are the same] …" + "a" * 60 + "NEW")
    # one value is the start of the other: they part at character 403, where the short one ends
    longer = old + "z" * 400
    assert wc.show_pair(old, longer) == (
        "[first 343 characters are the same] …" + "a" * 57 + "OLD",
        "[first 343 characters are the same] …" + "a" * 57 + "OLD" + "z" * 240 + "…")
    assert wc.show_pair("abc", "abd") == ("abc", "abd")
    assert wc.show_pair("b" + "a" * 400, "c" + "a" * 400) == ("b" + "a" * 298 + "…", "c" + "a" * 298 + "…")
    assert wc.show_pair(None, ["x | y"]) == ("(none)", '["x \\| y"]')


def test_strict_json_reports_repeated_keys_and_refuses_nan():
    value, repeated = wc.parse_json_strict(b'{"a": 1, "a": 2, "b": {"c": 1, "c": 2, "c": 3}, "d": [1]}')
    assert value == {"a": 2, "b": {"c": 3}, "d": [1]}
    assert sorted((entry["key"], entry["times"]) for entry in repeated) == [("a", 2), ("c", 3)]
    assert wc.parse_json_strict('{"a": 1}') == ({"a": 1}, [])
    for bad in ('{"a": NaN}', '{"a": Infinity}', '{"a": -Infinity}', "<html></html>", b"\xff\xfe"):
        with pytest.raises(ValueError):
            wc.parse_json_strict(bad)


def test_tree_changes_by_path():
    old = {"info": {"version": "01", "gone": {"x": 1}, "same": [1, 2], "list": ["a", "b"]}, "top": 1}
    new = {"info": {"version": "02", "same": [1, 2], "list": ["b", "a"], "meta": {"k": "v"}}, "top": 1, "NEW": {"n": 1}}
    assert wc.tree_changes(old, new) == [
        {"path": ".NEW", "change": "added", "old": None, "new": {"n": 1}},
        {"path": ".info.gone", "change": "removed", "old": {"x": 1}, "new": None},
        {"path": ".info.list", "change": "order only", "old": ["a", "b"], "new": ["b", "a"]},
        {"path": ".info.meta", "change": "added", "old": None, "new": {"k": "v"}},
        {"path": ".info.version", "change": "changed", "old": "01", "new": "02"},
    ]
    assert wc.tree_changes(old, old) == []


def test_newest_release_reads_link_and_id_never_the_title():
    import re
    pattern = re.compile(r"^v\d+\Z", re.ASCII)
    order = lambda tag: int(tag[1:])                                  # noqa: E731
    def item(title, link_tag, guid_tag, published):
        return {"title": title, "link": f"https://github.com/x/y/releases/tag/{link_tag}",
                "guid": f"tag:github.com,2008:Repository/1/{guid_tag}", "published": published}
    items = [item("v99", "moving", "moving", "2099-01-01"),          # the title lies: not a release
             item("v9", "v9", "v9", "2026-03-01"),                    # updated last, but not the highest
             item("notes for ten", "v10", "v10", "2026-01-01"),       # highest version, odd title, oldest date
             item("v11", "v11", "v12", "2026-02-01")]                 # link and id disagree: ignored
    assert wc.newest_release(items, pattern, order) == {
        "tag": "v10", "updated": "2026-01-01", "link": "https://github.com/x/y/releases/tag/v10", "ignored": 1}
    assert wc.newest_release(items[:1], pattern, order) is None


def test_download_goes_through_the_allowlist(tmp_path):
    hosts = ["raw.githubusercontent.com"]
    url = "https://raw.githubusercontent.com/EXAMPLE/rules/v1/rules.json"
    net = Web({url: Reply(b'{"a": 1}')})
    got = wc.download(url, tmp_path / "v1" / "rules.json", hosts, open_url=net, sleep=no_sleep)
    assert got["bytes"] == 8 and got["sha256"] == wc.sha256_file(tmp_path / "v1" / "rules.json")
    assert wc.load_json(tmp_path / "v1" / "rules.json") == {"a": 1}
    with pytest.raises(wf.HostNotAllowed):
        wc.download("https://example.com/rules.json", tmp_path / "x.json", hosts, open_url=net)
    assert not (tmp_path / "x.json").exists()
