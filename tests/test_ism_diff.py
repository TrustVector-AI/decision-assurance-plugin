"""ism_diff: fetch (cyber.gov.au first, mirror compared), and diff by control id on a
two-release EXAMPLE fixture: one control added, one removed, one with changed text,
and one whose applicability goes from PROTECTED only to ALL. No network."""

import json
import shutil
from pathlib import Path

import pytest

from scripts import ism_diff as im
from scripts import watch_common as wc
from scripts import watch_fetch as wf
from test_watch_fetch import Reply, Web, no_sleep

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "watch" / "ism"
OLD, NEW = "v2099.03.1", "v2099.06.2"
HOSTS = ["www.cyber.gov.au", "raw.githubusercontent.com", "github.com"]


def official(version: str, name: str) -> str:
    return im.AUTHORITATIVE.format(version=version, name=name)


def mirror(version: str, name: str) -> str:
    return im.MIRROR.format(version=version, name=name)


def net(version: str = NEW, official_ok: bool = True, tamper: str | None = None) -> Web:
    pages = {}
    for name in im.artifact_names():
        body = (FIXTURES / version / name).read_bytes()
        pages[official(version, name)] = Reply(body) if official_ok else TimeoutError("timed out")
        pages[mirror(version, name)] = Reply(body + b" " if name == tamper else body)
    return Web(pages)


@pytest.fixture
def result():
    return im.compare(OLD, NEW, FIXTURES)


def placed_by_hand(tmp_path, version: str = OLD) -> Path:
    """A releases folder holding `version` as a user would place it by hand, recorded by `fetch`."""
    shutil.copytree(FIXTURES / version, tmp_path / version)
    im.fetch(version, HOSTS, tmp_path, open_url=net(version, official_ok=False), sleep=no_sleep)
    return tmp_path


def test_flatten_reads_ids_props_and_place():
    controls = im.flatten(wc.load_json(FIXTURES / OLD / im.CATALOG))
    assert sorted(controls) == ["ism-9001", "ism-9002", "ism-9003", "ism-9004"]
    assert controls["ism-9002"] == {
        "id": "ism-9002", "class": "ISM-control", "title": "Control: ism-9002",
        "statement": "EXAMPLE: Example events are centrally logged.",
        "revision": "2", "updated": "Mar-99",
        "applicability": ["NC", "OS", "P", "S", "TS"], "essential_eight": ["ML2", "ML3"],
        "guideline": "Guidelines for examples", "section": "Example section", "topic": "Example topic",
        "deeper_groups": None, "parent": None,
        # what the control holds besides the fields above: its other props (here only the
        # namespace of the named ones, once each) and the statement part without its prose
        "other": {"props": [{"name": "revision", "ns": im.ISM_NS}, {"name": "updated", "ns": im.ISM_NS},
                            {"name": "applicability", "ns": im.ISM_NS},
                            {"name": "essential-eight-applicability", "ns": im.ISM_NS}],
                  "parts": [{"id": "ism-9002_smt", "name": "statement"}]},
    }
    assert controls["ism-9003"]["applicability"] == ["P"]


def test_one_added_one_removed_and_changed_by_control_id(result):
    diff = result["diff"]
    assert [row["ism_id"] for row in diff["added"]] == ["ISM-9005"]
    assert [row["ism_id"] for row in diff["removed"]] == ["ISM-9004"]
    assert [row["ism_id"] for row in diff["changed"]] == ["ISM-9002", "ISM-9003"]
    assert diff["unchanged"] == 1 and diff["counts"] == {"old": 4, "new": 4}
    assert (result["old"]["version"], result["new"]["version"]) == (OLD, NEW)


def test_changed_statement_and_revision(result):
    row = result["diff"]["changed"][0]
    assert row["kinds"] == ["statement", "revision"]
    by_field = {change["field"]: (change["old"], change["new"]) for change in row["changes"]}
    assert by_field["revision"] == ("2", "3") and by_field["updated"] == ("Mar-99", "Jun-99")
    assert by_field["statement"][1].endswith("retained for at least 18 months.")
    assert row["irap_scope_flag"] is True and row["irap_scope"] == ["NC", "OS", "P", "S", "TS"]


def test_applicability_from_protected_only_to_all(result):
    row = result["diff"]["changed"][1]
    assert row["ism_id"] == "ISM-9003" and "applicability" in row["kinds"]
    by_field = {change["field"]: (change["old"], change["new"]) for change in row["changes"]}
    assert by_field["applicability"] == (["P"], ["NC", "OS", "P", "S", "TS"])
    assert by_field["baselines"] == (
        ["PROTECTED"], ["NON_CLASSIFIED", "OFFICIAL_SENSITIVE", "PROTECTED", "SECRET", "TOP_SECRET"])
    assert row["irap_scope_flag"] is True and row["irap_scope"] == ["NC", "OS", "P", "S", "TS"]
    text = im.render(result)
    assert "| ISM-9003 | applicability | PROTECTED only (P) | ALL (NC, OS, P, S, TS) | NC, OS, P, S, TS |" in text


def test_added_and_removed_controls_carry_their_irap_scope(result):
    diff = result["diff"]
    assert diff["added"][0]["irap_scope"] == ["P", "S", "TS"]
    assert diff["added"][0]["essential_eight"] == ["ML1", "ML2", "ML3"]
    assert diff["removed"][0]["irap_scope"] == ["OS", "P"] and diff["removed"][0]["irap_scope_flag"] is True


def test_report_is_grouped_by_guideline_and_names_both_versions(result, tmp_path):
    md, js = im.write(result, tmp_path)
    assert (md.name, js.name) == ("v2099.03.1__v2099.06.2.md", "v2099.03.1__v2099.06.2.json")
    text = md.read_text()
    assert text.startswith("# ASD ISM OSCAL: v2099.03.1 to v2099.06.2")
    for needle in ("## Guidelines for examples", "### Added (1)", "### Removed (1)", "### Changed (2)",
                   "ISM-9005", "ISM-9004", "An IRAP assessment is made against the ISM current at the time",
                   "every resolved profile catalog holds exactly the controls"):
        assert needle in text, needle
    assert "MIRROR COPY" not in text and result["authoritative"] is True
    saved = json.loads(js.read_text())
    assert saved["diff"]["changed"][1]["irap_scope_flag"] is True


def test_a_control_that_only_moved_is_not_an_irap_scope_change():
    old, new = im.load_release(OLD, FIXTURES), im.load_release(OLD, FIXTURES)
    new["controls"]["ism-9001"] = {**new["controls"]["ism-9001"], "topic": "Another topic"}
    row = im.diff_releases(old, new)["changed"][0]
    assert row["kinds"] == ["moved"] and row["irap_scope_flag"] is False


def test_fetch_takes_cyber_gov_au_and_compares_the_mirror(tmp_path):
    web = net()
    manifest = im.fetch(NEW, HOSTS, tmp_path, mirror=True, open_url=web, sleep=no_sleep)
    assert manifest["authoritative_files"] == sorted(im.artifact_names()) == manifest["mirror_files"]
    assert manifest["mismatches"] == []
    assert all(entry["hashes_match"] is True for entry in manifest["files"].values())
    assert (tmp_path / NEW / im.CATALOG).is_file() and (tmp_path / NEW / "mirror" / im.CATALOG).is_file()
    assert im.load_release(NEW, tmp_path)["source"] == "cyber.gov.au"


def test_mirror_and_authoritative_hash_mismatch_is_reported_and_blocks_a_pin(tmp_path):
    manifest = im.fetch(NEW, HOSTS, tmp_path, mirror=True, open_url=net(tamper=im.CATALOG), sleep=no_sleep)
    assert manifest["mismatches"] == [im.CATALOG]
    assert manifest["files"][im.CATALOG]["hashes_match"] is False
    shutil.copytree(FIXTURES / OLD, tmp_path / OLD)
    text = im.render(im.compare(OLD, NEW, tmp_path))
    assert f"**Warning: mirror and cyber.gov.au copies differ for {NEW}:** {im.CATALOG}" in text
    with pytest.raises(im.IsmError, match="differ"):
        im.pin_release(NEW, "Jane Doe", tmp_path, tmp_path / "pins.json")
    assert not (tmp_path / "pins.json").exists()


def test_when_cyber_gov_au_is_down_the_mirror_diff_is_labelled_and_pins_only_with_from_mirror(tmp_path):
    web = net(official_ok=False)
    manifest = im.fetch(NEW, HOSTS, tmp_path, mirror=True, open_url=web, sleep=no_sleep)
    assert manifest["authoritative_files"] == [] and len(manifest["mirror_files"]) == 9
    # Only the first cyber.gov.au file is attempted (three tries), then the mirror for each.
    official_requests = [r.full_url for r in web.requests if "cyber.gov.au" in r.full_url]
    assert set(official_requests) == {official(NEW, im.CATALOG)} and len(official_requests) == 1 + wf.RETRIES
    assert "not attempted" in manifest["files"][im.resolved_name("PROTECTED")]["authoritative"]["error"]
    im.fetch(OLD, HOSTS, tmp_path, mirror=True, open_url=net(OLD, official_ok=False), sleep=no_sleep)
    result = im.compare(OLD, NEW, tmp_path)
    assert result["authoritative"] is False and result["new"]["source"] == "mirror"
    assert "> **MIRROR COPY. Detection only.**" in im.render(result)
    with pytest.raises(im.IsmError, match="use --from-mirror"):
        im.pin_release(NEW, "Jane Doe", tmp_path, tmp_path / "pins.json")
    pin = im.pin_release(NEW, "Jane Doe", tmp_path, tmp_path / "pins.json", from_mirror=True)
    assert pin["checks"]["copy"] == "mirror"
    assert pin["checks"]["authoritative_copy"] == "ASD GitHub mirror (cyber.gov.au not reachable)"
    assert pin["files"][im.CATALOG] == wc.sha256_file(tmp_path / NEW / "mirror" / im.CATALOG)


def test_files_placed_by_hand_count_as_the_authoritative_copy(tmp_path):
    shutil.copytree(FIXTURES / NEW, tmp_path / NEW)
    web = net(official_ok=False)
    manifest = im.fetch(NEW, HOSTS, tmp_path, mirror=True, open_url=web, sleep=no_sleep)
    assert not [r for r in web.requests if "cyber.gov.au" in r.full_url]
    assert manifest["mismatches"] == [] and len(manifest["authoritative_files"]) == 9
    pin = im.pin_release(NEW, "Jane Doe", tmp_path, tmp_path / "pins.json")
    assert pin["release"] == NEW and pin["files"][im.CATALOG] == wc.sha256_file(FIXTURES / NEW / im.CATALOG)


def test_fetch_refuses_hosts_outside_the_allowlist(tmp_path):
    with pytest.raises(wf.HostNotAllowed):
        im.fetch(NEW, ["github.com"], tmp_path, open_url=net(), sleep=no_sleep)


def test_profile_that_disagrees_with_the_props_is_flagged(tmp_path):
    shutil.copytree(FIXTURES / NEW, tmp_path / NEW)
    shutil.copy(FIXTURES / NEW / im.resolved_name("SECRET"), tmp_path / NEW / im.resolved_name("PROTECTED"))
    rows = {row["baseline"]: row for row in im.consistency(im.load_release(NEW, tmp_path))}
    assert rows["SECRET"]["agree"] is True
    assert rows["PROTECTED"]["agree"] is True  # same members in this fixture: P and S select the same controls
    shutil.copy(FIXTURES / NEW / im.resolved_name("E8_ML1"), tmp_path / NEW / im.resolved_name("PROTECTED"))
    rows = {row["baseline"]: row for row in im.consistency(im.load_release(NEW, tmp_path))}
    assert rows["PROTECTED"]["agree"] is False and rows["PROTECTED"]["only_prop"] == ["ism-9001", "ism-9002", "ism-9003"]


def test_versions_and_ids():
    assert im.normal_version("2026.09.4") == "v2026.09.4" == im.normal_version("v2026.09.4")
    for bad in ("main", "v2026.9.4", "../x"):
        with pytest.raises(im.IsmError):
            im.normal_version(bad)
    assert im.display_id("ism-0123") == "ISM-0123"
    assert im.display_id("ism-principle-gov-01") == "ISM-PRINCIPLE-GOV-01"
    assert im.describe_applicability([]) == "none" and im.describe_applicability(["OS", "P"]) == "OS, P"


def test_latest_reads_the_mirror_feed_for_detection():
    def entry(title, updated):
        return (f"<entry><id>x/{title}</id><updated>{updated}</updated>"
                f'<link href="https://github.com/AustralianCyberSecurityCentre/ism-oscal/releases/tag/{title}"/>'
                f"<title>{title}</title></entry>")
    feed = ('<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">'
            + entry("v2026.06.18", "2026-06-18T09:23:52Z") + entry("v2026.09.4", "2026-09-03T23:51:36Z")
            + "</feed>").encode()
    assert im.latest_version(HOSTS, open_url=Web({im.FEED: Reply(feed)}), sleep=no_sleep)["version"] == "v2026.09.4"


def test_show_cites_the_pinned_ism_release_from_cyber_gov_au_only(tmp_path):
    pins = tmp_path / "pins.json"
    none = im.show("ISM-9003", HOSTS, FIXTURES, pins, open_url=Web({}))
    assert none["usable"] is False and "no ISM release is pinned" in none["reason"]
    im.pin_release(OLD, "Jane Doe", placed_by_hand(tmp_path / "ism"), pins)
    feed = ('<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">'
            f"<entry><id>x/{NEW}</id><updated>2099-06-02T00:00:00Z</updated>"
            f'<link href="https://github.com/x/releases/tag/{NEW}"/><title>{NEW}</title></entry></feed>').encode()
    web = Web({official(OLD, im.CATALOG): Reply((FIXTURES / OLD / im.CATALOG).read_bytes()), im.FEED: Reply(feed)})
    found = im.show("ISM-9003", HOSTS, FIXTURES, pins, open_url=web, sleep=no_sleep)
    assert found["usable"] is True and found["ism_id"] == "ISM-9003" and found["release"] == OLD
    assert found["applicability"] == "PROTECTED only (P)"
    assert found["cite_as"].startswith("ISM-9003, ISM v2099.03.1, applicability PROTECTED only (P), checked ")
    assert found["note"] == "newer release exists: v2099.06.2"
    assert found["source_id"] == "asd-ism-oscal" and found["tier"] == "T2" and found["fallback"] is False
    assert all("raw.githubusercontent.com" not in request.full_url for request in web.requests)


def test_show_is_unverifiable_when_cyber_gov_au_does_not_answer(tmp_path):
    pins = tmp_path / "pins.json"
    im.pin_release(OLD, "Jane Doe", placed_by_hand(tmp_path / "ism"), pins)
    down = Web({official(OLD, im.CATALOG): TimeoutError("timed out"),
                im.MIRROR.format(version=OLD, name=im.CATALOG): TimeoutError("timed out")})
    found = im.show("ism-9003", HOSTS, FIXTURES, pins, open_url=down, sleep=no_sleep)
    assert found["usable"] is False and "Unverifiable" in found["reason"]
    assert "mirror could not be fetched either" in found["reason"]


def test_show_falls_back_to_the_mirror_when_cyber_gov_au_does_not_answer(tmp_path):
    pins = tmp_path / "pins.json"
    im.pin_release(OLD, "Jane Doe", placed_by_hand(tmp_path / "ism"), pins)
    body = (FIXTURES / OLD / im.CATALOG).read_bytes()
    web = Web({official(OLD, im.CATALOG): TimeoutError("timed out"),
               im.MIRROR.format(version=OLD, name=im.CATALOG): Reply(body), im.FEED: TimeoutError("timed out")})
    found = im.show("ISM-9003", HOSTS, FIXTURES, pins, open_url=web, sleep=no_sleep)
    assert found["usable"] is True and found["fallback"] is True
    assert found["source_id"] == "asd-ism-oscal-mirror" and found["tier"] == "T3"
    assert found["check_status"] == "needs user confirmation"
    assert found["url"] == im.MIRROR.format(version=OLD, name=im.CATALOG)
    assert "cyber.gov.au could not be fetched" in found["fallback_reason"]
    assert "(ASD GitHub mirror; cyber.gov.au not reachable)" in found["cite_as"]


def test_show_does_not_fall_back_when_cyber_gov_au_bytes_changed(tmp_path):
    pins = tmp_path / "pins.json"
    im.pin_release(OLD, "Jane Doe", placed_by_hand(tmp_path / "ism"), pins)
    body = (FIXTURES / OLD / im.CATALOG).read_bytes()
    web = Web({official(OLD, im.CATALOG): Reply(body + b" "),
               im.MIRROR.format(version=OLD, name=im.CATALOG): Reply(body)})
    found = im.show("ISM-9003", HOSTS, FIXTURES, pins, open_url=web, sleep=no_sleep)
    assert found["usable"] is False and "no longer match the pin" in found["reason"]
    assert all("raw.githubusercontent.com" not in request.full_url for request in web.requests)


def test_show_refuses_a_mirror_copy_that_does_not_match_the_pin(tmp_path):
    pins = tmp_path / "pins.json"
    im.pin_release(OLD, "Jane Doe", placed_by_hand(tmp_path / "ism"), pins)
    body = (FIXTURES / OLD / im.CATALOG).read_bytes()
    web = Web({official(OLD, im.CATALOG): TimeoutError("timed out"),
               im.MIRROR.format(version=OLD, name=im.CATALOG): Reply(body + b" ")})
    found = im.show("ISM-9003", HOSTS, FIXTURES, pins, open_url=web, sleep=no_sleep)
    assert found["usable"] is False and "does not match the pin" in found["reason"]
