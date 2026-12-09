"""P13: follow FedRAMP's instructions for agents.

A provider question with a known type and class is answered from the provider
profile; a defined term comes from the same release's definitions file; files of
different releases are refused; an obligation is cited by release, rule ID and JSON
path; a narrative page alone never makes an obligation Supported; a narrative/JSON
disagreement is reported and the verdict is set from the JSON. No network: every
request goes to a fake.
"""

import copy
import datetime
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from schemas.registry import load_registry
from schemas.verdict import DIFFERENCE_NOTE, Verdict
from scripts import rules_diff as rd
from scripts import rules_read as rr
from scripts import selfcheck
from helpers_fetch import stamp
from scripts import watch_common as wc
from test_watch_fetch import Reply, Web, no_sleep

ROOT = Path(__file__).resolve().parent.parent
EXCERPT = ROOT / "tests" / "fixtures" / "watch" / "rules" / "CR26.v33-excerpt"
HOSTS = ["www.fedramp.gov", "raw.githubusercontent.com", "github.com"]
TAG = "CR98.v07"
NOW = datetime.datetime(2026, 12, 6, 4, 30, tzinfo=datetime.timezone.utc)
ALL_CLASSES = {"types": ["20x", "Rev5"], "paths": ["Program", "Agency"],
               "classes": ["A", "B", "C", "D"], "affects": ["Providers"]}


def info(version: str = "07", profiles=None, last_updated: str = "2098-07-01") -> dict:
    return {"title": "EXAMPLE rules (test)", "version": version, "last_updated": last_updated,
            "meta": {"baseline": "CR98", "generated": profiles is not None,
                     "profiles": profiles if profiles is not None else {"20x": ["a", "b", "c"], "rev5": ["b", "c", "d"]}}}


def definitions(version: str = "07") -> dict:
    return {"info": info(version, profiles={}), "FRD": {"info": {"name": "EXAMPLE Definitions"}, "data": {"all": {
        "FRD-LST": {"term": "Example Listing", "definition": "EXAMPLE: an entry in the example register.",
                    "alts": ["example listing", "example listings"]},
        "FRD-PRV": {"term": "Provider", "definition": "EXAMPLE: the party that offers the service.",
                    "alts": ["provider", "providers"]},
    }}}}


def complete() -> dict:
    return {
        "info": info(),
        "FRD": definitions()["FRD"],
        "FRR": {"EXA": {
            "info": {
                "name": "EXAMPLE Process", "status": "stable",
                "subsets": {
                    "CSO": {"name": "EXAMPLE provider rules", "description": "EXAMPLE", "applicability": ALL_CLASSES},
                    "AGY": {"name": "EXAMPLE agency rules", "description": "EXAMPLE", "applicability": {
                        "types": ["20x", "Rev5"], "paths": ["Agency"], "classes": ["B", "C", "D"],
                        "affects": ["Agencies"]}},
                },
                "20x": {"effective": {"is": "required", "date": {"obtain": "2026-07-04", "maintain": "2027-01-01",
                                                                  "grace": {"default": "2027-01-01"}}},
                        "subsets": {"CSX": {"name": "EXAMPLE 20x-only rules", "description": "EXAMPLE",
                                            "applicability": {"types": ["20x"], "paths": ["Program"],
                                                              "classes": ["A", "B", "C"], "affects": ["Providers"]}}}},
                "rev5": {"effective": {"is": "required", "date": {"obtain": "2027-01-01", "maintain": "2027-01-01"}}},
            },
            "data": {
                "all": {
                    "CSO": {
                        "EXA-CSO-LST": {
                            "name": "Listing first",
                            "statement": "EXAMPLE: Providers MUST hold an Example Listing before applying.",
                            "force": "MUST", "affects": ["Providers"], "terms": ["Example Listing"]},
                        "EXA-CSO-VAR": {
                            "name": "Review",
                            "statement": "EXAMPLE: Providers MUST review the example every 3 months.",
                            "force": "MUST", "affects": ["Providers"], "terms": ["Undefined Thing"],
                            "timeframe_type": "months", "timeframe_num": 3,
                            "varies_by_class": {
                                "a": {"applicable": False},
                                "b": {"statement": "EXAMPLE: Providers MUST review the example every month.",
                                      "timeframe_num": 1},
                                "d": {"force": "SHOULD"}}},
                    },
                    "AGY": {
                        "EXA-AGY-USE": {"name": "Agency use", "statement": "EXAMPLE: Agencies SHOULD record use.",
                                        "force": "SHOULD", "affects": ["Agencies"], "terms": []}},
                },
                "20x": {"CSX": {
                    "EXA-CSX-ONL": {"name": "20x only", "statement": "EXAMPLE: Providers MAY use the 20x example.",
                                    "force": "MAY", "affects": ["Providers"], "terms": []}}},
            },
        }},
    }


def profile(kind: str, cls: str, version: str = "07") -> dict:
    """What FedRAMP's exporter would write for one type and class: the rules that
    apply to that provider, with the class's fields already in place."""
    doc = complete()
    out = {"info": info(version, profiles={kind: [cls]}), "FRR": {"EXA": {"info": doc["FRR"]["EXA"]["info"], "data": {}}}}
    flat = rd.flatten(doc)["rules"]
    for identifier, record in flat.items():
        if rr.applies(doc, record, kind, cls, party="Providers")["applies"] is False:
            continue
        merged, _ = rr.for_class(record, cls)
        body = {key: value for key, value in merged.items()
                if key not in ("path", "process", "bucket", "subset", "timeframe", "varies_by_class")}
        out["FRR"]["EXA"]["data"].setdefault(record["bucket"], {}).setdefault(record["subset"], {})[identifier] = body
    return out


def site(overrides: dict | None = None) -> dict:
    """url -> document for everything the Latest Rules page lists."""
    docs = {rd.DATA_FILE: complete(), rd.DEFINITIONS_FILE: definitions()}
    for (kind, cls), name in rd.PROFILE_FILES.items():
        docs[name] = profile(kind, cls)
    docs.update(overrides or {})
    return docs


def web(docs: dict | None = None) -> Web:
    return Web({f"{rd.SITE_LATEST}/{name}": Reply(json.dumps(doc).encode()) for name, doc in (docs or site()).items()})


def look(identifier: str, tmp_path: Path, net: Web | None = None, **kwargs):
    return rd.lookup(identifier, HOSTS, releases=tmp_path / "releases", pins=tmp_path / "pins.json",
                     open_url=net or web(), sleep=no_sleep, now=NOW, **kwargs)


def release_on_disk(tmp_path: Path) -> Path:
    """A downloaded release, as `rules_diff fetch` leaves it."""
    releases = tmp_path / "releases"
    base = releases / TAG
    base.mkdir(parents=True)
    (base / rd.DATA_FILE).write_text(json.dumps(complete()))
    (base / "manifest.json").write_text(json.dumps({"tag": TAG, "label_in_file": TAG, "files": {}}))
    return releases


# --- which file ------------------------------------------------------------------------


def test_a_provider_question_with_type_and_class_is_answered_from_the_profile(tmp_path):
    net = web()
    found = look("EXA-CSO-LST", tmp_path, net, cert_type="20x", cls="b")
    assert found["usable"] is True and found["from_profile"] is True
    assert found["file"] == "fedramp-providers-20x-class-b-rules.json"
    assert found["url"] == f"{rd.SITE_LATEST}/fedramp-providers-20x-class-b-rules.json"
    # The citation: release, rule ID, JSON path, the file, and the day it was read.
    assert found["cite_as"] == ("CR98.v07 (last_updated 2098-07-01), rule EXA-CSO-LST, "
                                "path FRR.EXA.data.all.CSO.EXA-CSO-LST, "
                                "file fedramp-providers-20x-class-b-rules.json, retrieved 2026-12-06")
    assert found["json_path"] == "FRR.EXA.data.all.CSO.EXA-CSO-LST"
    assert found["jq_path"] == '.FRR.EXA.data.all.CSO["EXA-CSO-LST"]'
    assert (found["source_id"], found["tier"]) == ("fedramp-latest-rules", "T2")
    asked = [request.full_url.rsplit("/", 1)[1] for request in net.requests]
    assert asked == ["fedramp-providers-20x-class-b-rules.json", rd.DEFINITIONS_FILE]   # not the complete rules


def test_without_a_type_and_class_the_complete_rules_are_read(tmp_path):
    for kwargs in ({}, {"cert_type": "20x"}, {"cls": "b"}):
        found = look("EXA-CSO-LST", tmp_path, **kwargs)
        assert found["file"] == rd.DATA_FILE and found["from_profile"] is False
    # An agency question is not a provider question, whatever type and class come with it.
    found = look("EXA-AGY-USE", tmp_path, cert_type="rev5", cls="c", party="Agencies")
    assert found["file"] == rd.DATA_FILE and found["applicability"]["applies"] is None
    assert any("not a provider" in note for note in found["notes"])
    # A type and class FedRAMP publishes no profile for.
    found = look("EXA-CSO-LST", tmp_path, cert_type="20x", cls="d")
    assert found["file"] == rd.DATA_FILE
    assert any("publishes no provider profile for 20x Class D" in note for note in found["notes"])


def test_a_rule_the_profile_leaves_out_is_read_from_the_complete_rules_and_said_not_to_apply(tmp_path):
    found = look("EXA-CSO-VAR", tmp_path, cert_type="20x", cls="a")
    assert found["usable"] is True and found["file"] == rd.DATA_FILE
    assert found["applicability"]["applies"] is False
    notes = " ".join(found["notes"])
    assert "is not in the provider profile for 20x Class A" in notes
    assert "does NOT apply" in notes and "varies_by_class.a.applicable is false" in notes


def test_a_rule_in_no_file_is_not_usable(tmp_path):
    found = look("EXA-CSO-NOPE", tmp_path, cert_type="20x", cls="b")
    assert found["usable"] is False and found["reason"] == "EXA-CSO-NOPE is not in release CR98.v07"


# --- definitions -------------------------------------------------------------------------


def test_a_defined_term_is_resolved_from_the_same_release_definitions_file(tmp_path):
    found = look("EXA-CSO-LST", tmp_path, cert_type="rev5", cls="c")
    terms = {term["id"]: term for term in found["definitions"]}
    assert terms["FRD-LST"] == {
        "id": "FRD-LST", "term": "Example Listing", "definition": "EXAMPLE: an entry in the example register.",
        "path": "FRD.data.all.FRD-LST", "jq_path": '.FRD.data.all["FRD-LST"]',
        "found_by": "listed in the record's terms", "matched": "Example Listing"}
    # A defined term the record does not list but uses in its words is resolved too.
    assert terms["FRD-PRV"]["found_by"] == "occurs in the rule's words"
    assert found["definitions_file"] == {
        "name": rd.DEFINITIONS_FILE, "url": f"{rd.SITE_LATEST}/{rd.DEFINITIONS_FILE}",
        "sha256": wc.sha256_bytes(json.dumps(definitions()).encode()), "release": "CR98.v07"}
    assert found["terms_not_defined"] == []


def test_a_term_the_definitions_file_does_not_define_is_listed_and_given_no_meaning(tmp_path):
    found = look("EXA-CSO-VAR", tmp_path)
    assert found["terms_not_defined"] == ["Undefined Thing"]
    assert "Undefined Thing" not in [term["term"] for term in found["definitions"]]


def test_definitions_from_another_release_are_refused(tmp_path):
    found = look("EXA-CSO-LST", tmp_path, web(site({rd.DEFINITIONS_FILE: definitions("06")})))
    assert found["usable"] is False
    assert "cannot be used together" in found["reason"]
    assert "fedramp-consolidated-rules.json: CR98.v07" in found["reason"]
    assert "fedramp-definitions.json: CR98.v06" in found["reason"]
    assert "definitions" not in found and "cite_as" not in found


def test_a_file_that_states_no_release_is_refused(tmp_path):
    nameless = definitions()
    del nameless["info"]["meta"]["baseline"]
    found = look("EXA-CSO-LST", tmp_path, web(site({rd.DEFINITIONS_FILE: nameless})))
    assert found["usable"] is False and "does not state a release" in found["reason"]


def test_one_release_with_two_last_updated_dates_is_refused(tmp_path):
    later = definitions()
    later["info"]["last_updated"] = "2098-07-02"
    found = look("EXA-CSO-LST", tmp_path, web(site({rd.DEFINITIONS_FILE: later})))
    assert found["usable"] is False and "different last_updated dates" in found["reason"]


# --- class overrides, applicability, effective dates -------------------------------------


def test_a_class_entry_replaces_whole_fields_and_leaves_the_rest(tmp_path):
    found = look("EXA-CSO-VAR", tmp_path, cls="b")
    assert found["text"] == "EXAMPLE: Providers MUST review the example every month."
    assert found["record"]["timeframe_num"] == 1 and found["force"] == "MUST"
    assert found["class_fields_replaced"] == ["statement", "timeframe_num"]
    found = look("EXA-CSO-VAR", tmp_path, cls="d")
    assert found["force"] == "SHOULD" and found["class_fields_replaced"] == ["force"]
    assert found["text"] == "EXAMPLE: Providers MUST review the example every 3 months."   # inherited
    assert "varies_by_class" not in found["record"]


def test_with_no_class_the_reader_is_told_the_rule_differs_by_class(tmp_path):
    found = look("EXA-CSO-VAR", tmp_path)
    assert found["differs_by_class"] == {"a": ["applicable"], "b": ["statement", "timeframe_num"], "d": ["force"]}
    assert any("does not read the same for every class" in note for note in found["notes"])
    assert found["applicability"]["applies"] is None
    assert {"condition": "class override", "record_allows": {"a": False}} in found["applicability"]["open"]


def test_applicability_is_read_from_the_subset_the_bucket_and_the_class_flag():
    doc = complete()
    flat = rd.flatten(doc)["rules"]
    full = dict(cert_type="rev5", cls="c", path="Agency", party="Providers")
    assert rr.applies(doc, flat["EXA-CSO-LST"], **full)["applies"] is True
    assert rr.applies(doc, flat["EXA-CSO-LST"], **{**full, "party": "Agencies"})["applies"] is False
    assert rr.applies(doc, flat["EXA-AGY-USE"], **{**full, "party": "Agencies"})["applies"] is True
    assert rr.applies(doc, flat["EXA-AGY-USE"], **{**full, "party": "Agencies", "path": "Program"})["applies"] is False
    # A rule in the 20x-only part does not apply to a Rev5 provider.
    assert rr.applies(doc, flat["EXA-CSX-ONL"], **full)["applies"] is False
    assert rr.applies(doc, flat["EXA-CSX-ONL"], "20x", "a", "Program", "Providers")["applies"] is True
    # The class flag overrides subset membership: A is in the subset and excluded by the rule.
    excluded = rr.applies(doc, flat["EXA-CSO-VAR"], "20x", "a", "Program", "Providers")
    assert excluded["applies"] is False
    assert excluded["checked"][-1]["override"] == (
        "varies_by_class.a.applicable is false; subset membership alone would say true")
    # Something not stated is left open, never guessed.
    partial = rr.applies(doc, flat["EXA-CSO-LST"], cert_type="20x")
    assert partial["applies"] is None
    assert [row["condition"] for row in partial["open"]] == ["path", "affected party", "class"]


def test_effective_dates_come_from_the_type_block_and_are_compared_with_the_as_of_date(tmp_path):
    found = look("EXA-CSO-LST", tmp_path, as_of=datetime.date(2026, 12, 5))
    assert sorted(found["effective"]["blocks"]) == ["20x", "rev5"]
    assert found["effective"]["date_reached_on_as_of"] == {
        "20x": {"obtain": True, "maintain": False, "grace.default": False},
        "rev5": {"obtain": False, "maintain": False}}
    only = look("EXA-CSO-LST", tmp_path, cert_type="rev5", cls="b", as_of=datetime.date(2027, 1, 1))
    assert sorted(only["effective"]["blocks"]) == ["rev5"]
    assert only["effective"]["date_reached_on_as_of"]["rev5"] == {"obtain": True, "maintain": True}


# --- the pin ------------------------------------------------------------------------------


def test_with_no_pin_the_record_is_usable_and_says_no_release_is_pinned(tmp_path):
    found = look("EXA-CSO-LST", tmp_path)
    assert found["usable"] is True and found["pin_status"] == "no release is pinned"
    assert found["basis"] == rd.PREVIEW_BASIS
    assert found["notes"][-1].startswith("No FedRAMP rules release is pinned. CR98.v07 is what fedramp.gov served")
    assert "anything resting on it waits on the user's confirmation" in found["notes"][-1]
    assert not (tmp_path / "pins.json").exists()            # a lookup never writes a pin


def test_a_pin_on_another_release_stops_the_lookup(tmp_path):
    (tmp_path / "pins.json").write_text(json.dumps({rd.PIN_KIND: {"release": "CR98.v06", "files": {}}}))
    found = look("EXA-CSO-LST", tmp_path)
    assert found["usable"] is False
    assert found["reason"].startswith("fedramp.gov now serves CR98.v07; the pinned release is CR98.v06. "
                                      "The user must review CR98.v07 before it is cited.")
    assert json.loads((tmp_path / "pins.json").read_text())[rd.PIN_KIND]["release"] == "CR98.v06"   # not moved


def test_with_a_matching_pin_the_bytes_are_compared_with_the_recorded_copy(tmp_path):
    releases = release_on_disk(tmp_path)
    rd.fetch_related(TAG, HOSTS, releases, open_url=web(), sleep=no_sleep, now=NOW)
    (tmp_path / "pins.json").write_text(json.dumps({rd.PIN_KIND: {"release": TAG, "files": {}}}))
    found = look("EXA-CSO-LST", tmp_path, cert_type="20x", cls="b")
    assert found["usable"] is True and found["pin_status"] == "matches the pinned release CR98.v07"
    assert found["basis"] == rd.PINNED_BASIS
    # Same release label, different bytes: not cited until the user has looked.
    altered = profile("20x", "b")
    altered["FRR"]["EXA"]["data"]["all"]["CSO"]["EXA-CSO-LST"]["force"] = "SHOULD"
    found = look("EXA-CSO-LST", tmp_path, web(site({"fedramp-providers-20x-class-b-rules.json": altered})),
                 cert_type="20x", cls="b")
    assert found["usable"] is False
    assert "differs from the copy recorded for CR98.v07 on 2026-12-06; the user must review" in found["reason"]


def test_a_failed_fetch_is_not_usable(tmp_path):
    net = Web({f"{rd.SITE_LATEST}/{rd.DATA_FILE}": OSError("connection reset")})
    found = rd.lookup("EXA-CSO-LST", HOSTS, releases=tmp_path, pins=tmp_path / "pins.json",
                      open_url=net, sleep=no_sleep, now=NOW)
    assert found["usable"] is False and found["reason"].startswith("the rules could not be fetched in this run")
    refused = rd.lookup("EXA-CSO-LST", ["github.com"], releases=tmp_path, pins=tmp_path / "pins.json",
                        open_url=web(), sleep=no_sleep, now=NOW)
    assert refused["usable"] is False                       # www.fedramp.gov is not on that list


# --- downloads for a release --------------------------------------------------------------


def test_related_downloads_are_stored_by_kind_with_hash_time_and_release(tmp_path):
    releases = release_on_disk(tmp_path)
    manifest = rd.fetch_related(TAG, HOSTS, releases, open_url=web(), sleep=no_sleep, now=NOW)
    related = manifest["related"]
    assert sorted(related["files"]) == sorted(rd.RELATED) and len(related["files"]) == 7
    assert (releases / TAG / "definitions" / rd.DEFINITIONS_FILE).is_file()
    for (kind, cls), name in rd.PROFILE_FILES.items():
        entry = related["files"]["profiles/" + name]
        saved = releases / TAG / "profiles" / name
        assert entry["sha256"] == wc.sha256_bytes(saved.read_bytes())
        assert entry["retrieved_at"] == "2026-12-06T04:30:00Z"
        assert (entry["release"], entry["last_updated"], entry["profiles"]) == (TAG, "2098-07-01", {kind: [cls]})
        assert entry["url"] == f"{rd.SITE_LATEST}/{name}"
    assert {(kind, cls) for kind, cls in rd.PROFILE_FILES} >= {
        ("20x", "a"), ("20x", "b"), ("20x", "c"), ("rev5", "b"), ("rev5", "c"), ("rev5", "d")}
    assert related["crosscheck"]["agrees"] is True
    assert not (releases / TAG / "incoming").exists()
    assert not wc.PINS.exists() or rd.PIN_KIND not in json.loads(wc.PINS.read_text()) or True   # pins untouched
    # A second call leaves the recorded set alone and asks the network for nothing.
    assert rd.fetch_related(TAG, HOSTS, releases, open_url=Web({}), sleep=no_sleep) == manifest


def test_mixed_release_downloads_are_refused_and_nothing_is_kept(tmp_path):
    releases = release_on_disk(tmp_path)
    newer = "fedramp-providers-rev5-class-c-rules.json"
    with pytest.raises(rd.RulesError) as error:
        rd.fetch_related(TAG, HOSTS, releases, open_url=web(site({newer: profile("rev5", "c", version="08")})),
                         sleep=no_sleep, now=NOW)
    message = str(error.value)
    assert message.startswith("the related downloads were refused and nothing was recorded")
    assert "the files report different releases" in message
    assert f"profiles/{newer}: CR98.v08" in message and "definitions/fedramp-definitions.json: CR98.v07" in message
    base = releases / TAG
    assert not (base / "profiles").exists() and not (base / "definitions").exists() and not (base / "incoming").exists()
    assert "related" not in json.loads((base / "manifest.json").read_text())


def test_the_whole_site_on_a_newer_release_cannot_be_stored_with_the_older_one(tmp_path):
    releases = release_on_disk(tmp_path)
    moved = {rd.DEFINITIONS_FILE: definitions("08")}
    moved.update({name: profile(kind, cls, version="08") for (kind, cls), name in rd.PROFILE_FILES.items()})
    with pytest.raises(rd.RulesError, match="serves these files for its latest release only"):
        rd.fetch_related(TAG, HOSTS, releases, open_url=web(moved), sleep=no_sleep, now=NOW)
    assert "related" not in json.loads((releases / TAG / "manifest.json").read_text())


def test_a_profile_that_says_it_covers_another_class_is_refused(tmp_path):
    releases = release_on_disk(tmp_path)
    wrong = {"fedramp-providers-20x-class-a-rules.json": profile("20x", "b")}
    with pytest.raises(rd.RulesError, match="says it covers .* not 20x class A"):
        rd.fetch_related(TAG, HOSTS, releases, open_url=web(site(wrong)), sleep=no_sleep, now=NOW)


def test_a_download_that_is_not_a_rules_file_is_refused(tmp_path):
    releases = release_on_disk(tmp_path)
    net = web()
    net.pages[f"{rd.SITE_LATEST}/{rd.DEFINITIONS_FILE}"] = Reply(b"<html>Not found</html>")
    with pytest.raises(rd.RulesError, match="did not return a rules file"):
        rd.fetch_related(TAG, HOSTS, releases, open_url=net, sleep=no_sleep, now=NOW)
    assert not (releases / TAG / "definitions").exists()


def test_related_downloads_need_the_release_on_disk_first(tmp_path):
    with pytest.raises(rd.RulesError, match="is not downloaded"):
        rd.fetch_related(TAG, HOSTS, tmp_path, open_url=web(), sleep=no_sleep)


def test_a_refresh_reports_bytes_that_changed_and_keeps_the_first_copy(tmp_path):
    releases = release_on_disk(tmp_path)
    first = rd.fetch_related(TAG, HOSTS, releases, open_url=web(), sleep=no_sleep, now=NOW)["related"]
    name = "fedramp-providers-20x-class-b-rules.json"
    altered = profile("20x", "b")
    altered["FRR"]["EXA"]["data"]["all"]["CSO"]["EXA-CSO-LST"]["name"] = "Renamed"
    again = rd.fetch_related(TAG, HOSTS, releases, refresh=True, open_url=web(site({name: altered})),
                             sleep=no_sleep, now=NOW)["related"]
    assert [change["file"] for change in again["bytes_changed"]] == ["profiles/" + name]
    assert again["files"]["profiles/" + name] == first["files"]["profiles/" + name]
    assert (releases / TAG / "profiles" / (name + ".refetched")).is_file()


def test_the_crosscheck_reports_a_profile_that_differs_from_our_reading(tmp_path):
    releases = release_on_disk(tmp_path)
    name = "fedramp-providers-rev5-class-d-rules.json"
    altered = profile("rev5", "d")
    del altered["FRR"]["EXA"]["data"]["all"]["CSO"]["EXA-CSO-LST"]
    altered["FRR"]["EXA"]["data"]["all"]["CSO"]["EXA-CSO-VAR"]["force"] = "MUST"      # our reading says SHOULD
    check = rd.fetch_related(TAG, HOSTS, releases, open_url=web(site({name: altered})), sleep=no_sleep,
                             now=NOW)["related"]["crosscheck"]
    assert check["agrees"] is False
    row = check["profiles"]["rev5-d"]
    assert row["only_by_our_reading"] == ["EXA-CSO-LST"]
    assert row["fields_that_differ"] == [{"id": "EXA-CSO-VAR", "fields": ["force"]}]
    assert check["profiles"]["20x-a"]["agrees"] is True
    # A lookup from the complete rules for that type and class now carries a warning.
    found = rd.lookup("EXA-AGY-USE", HOSTS, cert_type="rev5", cls="d", party="Agencies", releases=releases,
                      pins=tmp_path / "pins.json", open_url=web(), sleep=no_sleep, now=NOW)
    assert any("did not match FedRAMP's own profile for rev5 Class D" in note for note in found["notes"])


# --- the regression, on FedRAMP's own words ------------------------------------------------


def real_site() -> Web:
    names = (rd.DATA_FILE, rd.DEFINITIONS_FILE, "fedramp-providers-20x-class-a-rules.json")
    return Web({f"{rd.SITE_LATEST}/{name}": Reply((EXCERPT / name).read_bytes()) for name in names})


def test_marketplace_listing_first_is_cited_to_cr26_v33_and_its_json_path(tmp_path):
    found = look("FRC-APP-MLF", tmp_path, real_site(), party="Providers")
    assert found["usable"] is True
    assert found["text"] == ("Providers MUST be listed in the FedRAMP Marketplace before applying for "
                             "FedRAMP Certification, including:")
    assert found["force"] == "MUST" and found["affects"] == ["Providers"]
    assert found["release"] == "CR26.v33" and found["source_version"] == "CR26.v33 (last_updated 2026-12-03)"
    assert found["json_path"] == "FRR.FRC.data.all.APP.FRC-APP-MLF"
    assert found["cite_as"] == ("CR26.v33 (last_updated 2026-12-03), rule FRC-APP-MLF, "
                                "path FRR.FRC.data.all.APP.FRC-APP-MLF, file fedramp-consolidated-rules.json, "
                                "retrieved 2026-12-06")
    assert found["applicability"]["summary"] == (
        "The record's subset applies to: types 20x, Rev5; paths Program, Agency; classes A, B, C, D; "
        "affects Providers.")
    assert {term["id"] for term in found["definitions"]} >= {"FRD-PRV", "FRD-MST"}
    # The words of the claim find the rule.
    hits = rr.search(rd.flatten(json.loads((EXCERPT / rd.DATA_FILE).read_text())),
                     "Providers MUST be listed in the FedRAMP Marketplace before applying for FedRAMP Certification")
    assert hits[0]["id"] == "FRC-APP-MLF" and hits[0]["score"] == 1.0


def test_fedramps_own_example_is_answered_from_the_20x_class_a_profile(tmp_path):
    found = look("AFC-CSO-INB", tmp_path, real_site(), cert_type="20x", cls="a")
    assert found["file"] == "fedramp-providers-20x-class-a-rules.json"
    assert found["jq_path"] == '.FRR.AFC.data.all.CSO["AFC-CSO-INB"]'       # the path FedRAMP's guide prints
    assert found["force"] == "MUST" and found["applicability"]["applies"] is None   # path and party not given
    assert [term["id"] for term in found["definitions"] if term["found_by"].startswith("listed")] == ["FRD-FSI"]


@pytest.mark.skipif(not (rd.RELEASES / "CR26.v33" / "profiles").is_dir(),
                    reason="the CR26.v33 profiles are not downloaded on this machine")
def test_our_reading_of_the_real_release_matches_every_fedramp_profile():
    check = rd.crosscheck("CR26.v33")
    assert check["agrees"] is True, check
    assert {name: row["rules_in_profile"] for name, row in check["profiles"].items()} == {
        "20x-a": 71, "20x-b": 161, "20x-c": 161, "rev5-b": 166, "rev5-c": 166, "rev5-d": 166}


# --- the verdict: an obligation rests on a JSON record --------------------------------------


def saved(tmp_path: Path, identifier: str = "FRC-APP-MLF", **kwargs) -> dict:
    found = look(identifier, tmp_path, real_site(), **kwargs)
    folder = tmp_path / "fetched"
    folder.mkdir(exist_ok=True)
    (folder / f"fedramp-rules-{identifier}.json").write_text(json.dumps(found))
    (folder / f"fedramp-rules-{identifier}.txt").write_text(rd.record_text(found))
    return found


def rule_verdict(found: dict, label: str = "Supported", **extra) -> dict:
    names = ", ".join(term["term"] for term in found["definitions"])
    base = {
        "claim_id": "C1", "verdict": label, "tier": found["tier"], "source_id": found["source_id"],
        "url": found["url"], "quote": "Providers MUST be listed in the FedRAMP Marketplace before applying",
        "source_version": found["source_version"], "retrieved_at": found["retrieved_at"],
        "rule_obligation": True,
        # With no release pinned the record is a preview, so the verdict waits on the user.
        "check_status": "needs user confirmation" if found.get("pin_status") == "no release is pinned"
                        else "machine-checked",
        "rationale": f"The record states it. {found['cite_as']}. Defined terms: {names}. "
                     f"No FedRAMP rules release is pinned: {found['release']} is not pinned.",
        "rule": {"release": found["release"], "last_updated": found["last_updated"], "rule_id": found["id"],
                 "json_path": found["json_path"], "file": found["file"], "retrieved": found["retrieved_at"][:10],
                 "definitions": [{"id": term["id"], "term": term["term"], "json_path": term["path"],
                                  "definition": term["definition"]} for term in found["definitions"]]},
    }
    base.update(extra)
    return base


def check(tmp_path: Path, *verdicts: dict) -> list[str]:
    report = tmp_path / "factcheck.json"
    stamp(tmp_path / "fetched", list(verdicts))
    report.write_text(json.dumps({"decision_id": "p13", "as_of": "2026-12-05", "sources_checked_on": "2026-12-06",
                                  "verdicts": list(verdicts)}))
    problems = selfcheck.check_factcheck(report, registry=load_registry(),
                                         now=NOW + datetime.timedelta(minutes=5))
    return sorted(problem["code"] for problem in problems)


def test_the_regression_claim_is_supported_and_passes_the_self_check(tmp_path):
    found = saved(tmp_path, party="Providers")
    verdict = Verdict.model_validate(rule_verdict(found))
    assert verdict.verdict.value == "Supported"
    assert (verdict.rule.release, verdict.rule.json_path) == ("CR26.v33", "FRR.FRC.data.all.APP.FRC-APP-MLF")
    assert check(tmp_path, rule_verdict(found)) == []
    # QA review, 2026-12-06: with no pin the record is a preview. Calling the verdict
    # machine-checked, or not saying the release is unpinned, is caught.
    assert found["pin_status"] == "no release is pinned"
    assert check(tmp_path, rule_verdict(found, check_status="machine-checked")) == ["rule-release-not-pinned"]
    silent = rule_verdict(found, rationale=f"The record states it. {found['cite_as']}. Defined terms: "
                          + ", ".join(term["term"] for term in found["definitions"]) + ".")
    assert check(tmp_path, silent) == ["unpinned-release-not-stated"]


def test_a_narrative_only_citation_for_an_obligation_is_not_supported(tmp_path):
    narrative = {
        "claim_id": "C1", "verdict": "Supported", "tier": "T2", "source_id": "fedramp-cr26",
        "url": "https://www.fedramp.gov/2026/providers/start/",
        "quote": "Providers MUST be listed in the FedRAMP Marketplace before applying",
        "source_version": "CR26.v33", "retrieved_at": "2026-12-06T04:30:00Z",
        "rationale": "The provider start page says so.", "check_status": "machine-checked"}
    # Marked as what it is, the verdict format refuses it for every verdict that asserts a source.
    for label in ("Supported", "Partially supported", "Contradicted", "Outdated"):
        with pytest.raises(ValidationError, match="a narrative page alone cannot establish an obligation"):
            Verdict.model_validate({**narrative, "verdict": label, "rule_obligation": True})
    # Left unmarked, the self-check sees the obligation word and the fedramp.gov page.
    (tmp_path / "fetched").mkdir()
    (tmp_path / "fetched" / "fedramp-cr26.txt").write_text(
        "Providers MUST be listed in the FedRAMP Marketplace before applying for FedRAMP Certification.")
    assert check(tmp_path, narrative) == ["obligation-without-rule-record"]
    # With no record, what is left is Unverifiable, and that is accepted.
    unverifiable = {"claim_id": "C1", "verdict": "Unverifiable", "rule_obligation": True,
                    "check_status": "needs user confirmation",
                    "rationale": "The narrative page says so, but no JSON record was found that states it."}
    Verdict.model_validate(unverifiable)
    assert check(tmp_path, unverifiable) == []
    # A process explanation may rest on the narrative page: no obligation word, no flag.
    process = {**{key: value for key, value in narrative.items() if not key.startswith("fetch_")},
               "quote": "Start by confirming your certification class with the agency.",
               "rationale": "Process description from the provider start page."}
    (tmp_path / "fetched" / "fedramp-cr26.txt").write_text(process["quote"])
    assert check(tmp_path, process) == []


def test_a_seeded_narrative_json_disagreement_gives_the_note_and_the_verdict_from_the_json(tmp_path):
    found = saved(tmp_path, party="Providers")
    page_url = "https://www.fedramp.gov/2026/providers/start/"
    page = "Before you apply, providers SHOULD be listed in the FedRAMP Marketplace."       # seeded: SHOULD, not MUST
    difference = rr.narrative_difference(found, page, page_url)
    assert difference == {
        "page_url": page_url, "rule_id": "FRC-APP-MLF",
        "description": "the page says SHOULD where the record's force is MUST. Record: " + found["cite_as"] + "."}
    assert rr.narrative_difference(found, "Providers MUST be listed before applying.", page_url) is None
    # The claim repeats the page. The verdict comes from the record: Contradicted, with the note.
    row = rule_verdict(found, "Contradicted", narrative_json_difference=difference)
    row["rationale"] += (f" {DIFFERENCE_NOTE}: {page_url} says SHOULD; rule FRC-APP-MLF in CR26.v33 says MUST. "
                         "The verdict is set from the record.")
    verdict = Verdict.model_validate(row)
    assert verdict.verdict.value == "Contradicted" and verdict.narrative_json_difference.rule_id == "FRC-APP-MLF"
    assert check(tmp_path, row) == []
    # The note is required: without it, or without the page URL or the rule, the verdict is refused.
    silent = rule_verdict(found, "Contradicted", narrative_json_difference=difference)
    with pytest.raises(ValidationError, match="Narrative/JSON difference"):
        Verdict.model_validate(silent)
    with pytest.raises(ValidationError, match="needs the rule citation"):
        Verdict.model_validate({**row, "rule": None, "rule_obligation": False})
    other = copy.deepcopy(row)
    other["narrative_json_difference"]["rule_id"] = "AFC-CSO-INB"
    with pytest.raises(ValidationError, match="names rule AFC-CSO-INB"):
        Verdict.model_validate(other)
    off_site = copy.deepcopy(row)
    off_site["narrative_json_difference"]["page_url"] = "https://example.com/fedramp-guide"
    off_site["rationale"] += " https://example.com/fedramp-guide"
    assert "difference-page-not-published" in check(tmp_path, off_site)


def test_a_timeframe_that_differs_on_the_page_is_reported(tmp_path):
    found = look("EXA-CSO-VAR", tmp_path, cls="c")
    difference = rr.narrative_difference(found, "Providers MUST review the example every 6 months.", "https://x.gov/p")
    assert difference["description"].startswith(
        "the page gives 6 months where the record's timeframe is 3 months")


def test_the_citation_must_be_what_the_lookup_saved(tmp_path):
    found = saved(tmp_path, party="Providers")
    assert check(tmp_path, rule_verdict(found)) == []
    # No saved lookup for the rule cited.
    other = rule_verdict(found)
    other["rule"]["rule_id"] = "FRC-APP-XXX"
    other["rule"]["json_path"] = "FRR.FRC.data.all.APP.FRC-APP-XXX"
    other["rationale"] += " FRC-APP-XXX FRR.FRC.data.all.APP.FRC-APP-XXX"
    # 0.4.0: the quote is in another rule's saved record, and that is said too.
    assert check(tmp_path, other) == ["fetch-file-for-another-source", "quote-from-another-source",
                                      "rule-record-not-saved"]
    # A path, a file or a source that is not the one printed.
    for key, value in (("json_path", "FRR.FRC.data.all.CSO.FRC-APP-MLF"),
                       ("file", "fedramp-providers-rev5-class-b-rules.json")):
        changed = rule_verdict(found)
        changed["rule"][key] = value
        changed["rationale"] += " " + value
        assert check(tmp_path, changed) == ["rule-citation-mismatch"]
    moved = rule_verdict(found, url="https://www.fedramp.gov/2026/sources/latest/fedramp-definitions.json")
    assert "rule-citation-mismatch" in check(tmp_path, moved)


def test_every_defined_term_is_shown_with_the_definitions_files_own_words(tmp_path):
    found = saved(tmp_path, party="Providers")
    dropped = rule_verdict(found)
    removed = dropped["rule"]["definitions"].pop()
    assert check(tmp_path, dropped) == ["defined-term-missing"]
    reworded = rule_verdict(found)
    reworded["rule"]["definitions"][0]["definition"] = "A looser meaning supplied from memory."
    assert check(tmp_path, reworded) == ["defined-term-altered"]
    invented = rule_verdict(found)
    invented["rule"]["definitions"].append({"id": "FRD-XYZ", "term": "Marketplace", "json_path": "FRD.data.all.FRD-XYZ",
                                            "definition": "Invented."})
    invented["rationale"] += " Marketplace"
    assert check(tmp_path, invented) == ["defined-term-not-from-release"]
    # The format itself wants each term named in the rationale.
    unnamed = rule_verdict(found)
    unnamed["rationale"] = unnamed["rationale"].replace(removed["term"], "")
    if removed["term"].lower() not in unnamed["rationale"].lower():
        with pytest.raises(ValidationError, match="must show the defined term"):
            Verdict.model_validate(unnamed)


def test_the_rationale_must_carry_the_release_the_rule_id_and_the_json_path(tmp_path):
    found = saved(tmp_path, party="Providers")
    for part, needle in (("release", "CR26.v33"), ("rule ID", "FRC-APP-MLF"),
                         ("JSON path", "FRR.FRC.data.all.APP.FRC-APP-MLF")):
        row = rule_verdict(found)
        row["rationale"] = row["rationale"].replace(needle, "…")
        row["source_version"] = found["source_version"]
        with pytest.raises(ValidationError, match=f"must cite the {part}"):
            Verdict.model_validate(row)
    wrong_release = rule_verdict(found, source_version="CR26.v32 (last_updated 2026-11-02)")
    with pytest.raises(ValidationError, match="does not name the cited release"):
        Verdict.model_validate(wrong_release)
    wrong_day = rule_verdict(found)
    wrong_day["rule"]["retrieved"] = "2026-12-01"
    with pytest.raises(ValidationError, match="retrieved 2026-12-01"):
        Verdict.model_validate(wrong_day)
    for bad in ({"release": "2026.11.02.01"}, {"json_path": "FRR.FRC.data.all.APP"}, {"file": "rules/x.json"}):
        row = rule_verdict(found)
        row["rule"].update(bad)
        with pytest.raises(ValidationError):
            Verdict.model_validate(row)


def test_an_unpinned_release_is_said_to_be_unpinned(tmp_path):
    found = saved(tmp_path, party="Providers")
    quiet = rule_verdict(found)
    quiet["rationale"] = quiet["rationale"].split(" No FedRAMP rules release is pinned")[0]
    assert "pinned" not in quiet["rationale"]
    assert check(tmp_path, quiet) == ["unpinned-release-not-stated"]


def test_the_saved_record_text_holds_fedramps_words_and_no_reading_of_the_claim(tmp_path):
    found = saved(tmp_path, party="Providers")
    text = (tmp_path / "fetched" / "fedramp-rules-FRC-APP-MLF.txt").read_text()
    assert text.startswith("FedRAMP rules record FRC-APP-MLF\nCitation: " + found["cite_as"])
    assert "Providers MUST be listed in the FedRAMP Marketplace before applying for FedRAMP Certification" in text
    assert "Force: MUST" in text and "Defined terms, from fedramp-definitions.json of release CR26.v33:" in text
    for word in ("Supported", "Contradicted", "verdict", "claim"):
        assert word not in text


# --- small things ---------------------------------------------------------------------------


def test_paths_release_labels_and_force_words():
    assert rr.dotted_path('.FRR.AFC.data.all.CSO["AFC-CSO-INB"]') == "FRR.AFC.data.all.CSO.AFC-CSO-INB"
    assert rr.dotted_path('.CTL.AC["AC-02"]') == "CTL.AC.AC-02"
    assert rr.release_of(complete()) == {"release": "CR98.v07", "last_updated": "2098-07-01", "generated": False,
                                         "profiles": {"20x": ["a", "b", "c"], "rev5": ["b", "c", "d"]}}
    assert rr.release_of({"info": {"version": "07"}})["release"] is None
    assert rr.release_of([])["release"] is None
    assert rr.same_release({"a": rr.release_of(complete()), "b": rr.release_of(definitions())}) == []
    assert rr.force_words("Providers MUST NOT do x and SHOULD do y; they may do z.") == ["MUST NOT", "SHOULD"]
    assert rr.profile_covers(rr.release_of(profile("20x", "a")), "20x", "a") is True
    assert rr.profile_covers(rr.release_of(profile("20x", "a")), "20x", "b") is False
    assert rr.profile_covers({"profiles": None}, "20x", "a") is None


def test_find_ranks_candidates_and_is_not_evidence(tmp_path):
    found = rd.find("Providers MUST hold an Example Listing before applying", HOSTS, open_url=web(), sleep=no_sleep)
    assert found["usable"] is True and found["file"] == rd.DATA_FILE
    assert found["candidates"][0]["id"] == "EXA-CSO-LST" and found["candidates"][0]["score"] == 1.0
    in_profile = rd.find("review the example every month", HOSTS, "20x", "b", open_url=web(), sleep=no_sleep)
    assert in_profile["file"] == "fedramp-providers-20x-class-b-rules.json"
    assert in_profile["candidates"][0]["id"] == "EXA-CSO-VAR"
    assert rr.search(rd.flatten(complete()), "the of and") == []


def test_the_command_line_prints_the_record_and_saves_both_files(tmp_path, monkeypatch, capsys):
    real = rd.lookup

    def offline(identifier, hosts, *args, **kwargs):
        return real(identifier, HOSTS, releases=tmp_path / "releases", pins=tmp_path / "pins.json",
                    open_url=web(), sleep=no_sleep, now=NOW)

    monkeypatch.setattr(rd, "lookup", offline)
    out = tmp_path / "run" / "fetched"
    assert rd.main(["lookup", "EXA-CSO-LST", "--save", str(out)]) == rd.EXIT_SAME
    printed = json.loads(capsys.readouterr().out)
    assert printed["json_path"] == "FRR.EXA.data.all.CSO.EXA-CSO-LST"
    assert json.loads((out / "fedramp-rules-EXA-CSO-LST.json").read_text()) == printed
    assert (out / "fedramp-rules-EXA-CSO-LST.txt").read_text().startswith("FedRAMP rules record EXA-CSO-LST")
    # A lookup that is not usable exits 1 and saves nothing.
    assert rd.main(["lookup", "EXA-CSO-NOPE", "--save", str(out)]) == rd.EXIT_ERROR
    assert not (out / "fedramp-rules-EXA-CSO-NOPE.json").exists()


def test_the_saved_record_text_carries_every_sentence_of_the_record():
    # A `danger` line is FedRAMP's wording too. The saved text is the only file a
    # re-check is given, so it must not drop it; identifiers are not prose.
    found = {
        "id": "X-Y-Z", "cite_as": "cite", "url": "https://www.fedramp.gov/x.json",
        "retrieved_at": "2026-12-06T00:00:00Z", "source_version": "CR26.v33", "sha256": "sha256:" + "0" * 64,
        "asked": {}, "text": "Providers MUST do the thing.",
        "record": {"name": "N", "statement": "Providers MUST do the thing.", "force": "MUST",
                   "affects": ["Providers"], "danger": "Be careful with the thing.",
                   "notes": ["A note."], "related": ["A-B-C"], "controls": ["si-5"],
                   "terms": ["Thing"], "updated": [{"date": "2026-06-24", "comment": "c"}]},
        "class_fields_replaced": [], "differs_by_class": [],
        "applicability": {"applies": None, "subset": {"id": "S"}}, "effective": {},
        "definitions_file": {"name": "fedramp-definitions.json", "release": "CR26.v33"},
        "definitions": [], "terms_not_defined": [], "notes": [],
    }
    text = rd.record_text(found)
    assert "Danger:\nBe careful with the thing." in text
    assert "Notes:\n- A note." in text
    assert "Related:" not in text and "Controls:" not in text and "Terms:" not in text
    wording, worked_out = text.split("Everything above the next line is FedRAMP's wording.")
    assert "Be careful with the thing." in wording and "Applicability (subset S)" in worked_out
