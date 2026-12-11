"""Download FedRAMP Consolidated Rules releases and diff them by identifier.
Standard library only.

    python3 -m scripts.rules_diff latest                 # newest dated release tag in the feed
    python3 -m scripts.rules_diff fetch CR26.v33         # download + check against its schema
    python3 -m scripts.rules_diff diff OLD NEW           # write the .md and .json diff
    python3 -m scripts.rules_diff run [--old T] [--new T]  # fetch, then diff pinned (or --old) -> newest (or --new)
    python3 -m scripts.rules_diff pin TAG --approved-by "<your name>" [--accept-unchecked-schema]
    python3 -m scripts.rules_diff show AFC-CSO-INB       # one record from the pinned release, re-fetched now
    python3 -m scripts.rules_diff related CR26.v33       # provider profiles + definitions for a downloaded release
    python3 -m scripts.rules_diff lookup FRC-APP-MLF [--type rev5 --class b] [--path Agency] [--party Providers]
                                                         # one record from the right file, fetched now, with the
                                                         # citation, applicability, dates and defined terms
    python3 -m scripts.rules_diff find "words of a claim" [--type 20x --class a]   # where to look; not evidence

NETWORK: HTTPS GET only, and only to hosts in watch/feeds.yaml `allowed_hosts`
(through scripts.watch_fetch.http_get). No POSTs, no credentials.

Each release is saved under watch/fedramp-rules/<tag>/ with a manifest of URLs, hashes
and the schema check. Diffs go to watch/fedramp-rules-diff/<old>__<new>.md and .json.

The pin (watch/pins.json, key `fedramp_rules`) is the release the fact checker cites.
`run` never moves it. Only `pin`, with a named approver, does. `pin` is run by that
person in their own terminal: it asks them to type `pin <TAG>` to confirm and refuses
to run without a terminal (scripts.approver.confirm_by_person). Claude shows the
command; it never runs it.

Exit codes: 0 no differences (or nothing to do), 10 differences written, 1 error.
"""

from __future__ import annotations

import argparse
import datetime
import json
import re
import shutil
import sys
from pathlib import Path

if __package__ in (None, ""):  # allow `python3 scripts/rules_diff.py`
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts import rules_read as rr
from scripts import watch_common as wc
from scripts import watch_fetch as wf
from scripts.mini_jsonschema import describe, validate

RELEASES = wc.WATCH / "fedramp-rules"
DIFFS = wc.WATCH / "fedramp-rules-diff"
PIN_KIND = "fedramp_rules"

REPO_RAW = "https://raw.githubusercontent.com/FedRAMP/rules"
FEED = "https://github.com/FedRAMP/rules/releases.atom"
DATA_FILE = "fedramp-consolidated-rules.json"
SCHEMA_FILE = "fedramp-consolidated-rules.schema.json"
SOURCES = {DATA_FILE: DATA_FILE, SCHEMA_FILE: "schemas/" + SCHEMA_FILE}

# The downloads FedRAMP's agent guide tells agents to use (watch/FEDRAMP_AGENT_GUIDE_NOTES.md):
# one provider profile per certification type and class, and a definitions file, listed
# on the Latest Rules page. fedramp.gov serves them only for its latest release; the
# release each file belongs to is read from the file itself.
LATEST_PAGE = "https://www.fedramp.gov/2026/sources/rules/"
SITE_LATEST = "https://www.fedramp.gov/2026/sources/latest"
DEFINITIONS_FILE = "fedramp-definitions.json"
PROFILE_FILES = {(kind, cls): f"fedramp-providers-{kind}-class-{cls}-rules.json"
                 for kind, cls in (("20x", "a"), ("20x", "b"), ("20x", "c"),
                                   ("rev5", "b"), ("rev5", "c"), ("rev5", "d"))}
REGISTRY_ID, REGISTRY_TIER = "fedramp-latest-rules", "T2"     # the registry entry a lookup is cited under
RELATED = {"definitions/" + DEFINITIONS_FILE: DEFINITIONS_FILE,
           **{"profiles/" + name: name for name in PROFILE_FILES.values()}}

# Tags that name one fixed release. Anything else in the feed (for example the moving
# tag "2026", which follows the newest release) is ignored. ASCII digits only, and
# nothing after the tag, not even a line break: a tag goes into a URL and a folder name.
RELEASE_TAG = re.compile(r"^(CR\d{2}\.v\d+|\d{4}\.\d{2}\.\d{2}\.\d{2})\Z", re.ASCII)

EXIT_SAME, EXIT_DIFFERENT, EXIT_ERROR = 0, 10, 1

# Which change each field counts as. A field that is not named here counts as "other",
# so a field FedRAMP adds later is still compared and reported.
CATEGORY = {
    "term": "statement", "statement": "statement", "following_information": "statement",
    "guidance": "statement",
    "affects": "applicability", "applicability": "applicability",
    "force": "class", "varies_by_class": "class", "assess_yearly_by_class": "class",
    "effective": "effective",
    "updated": "changelog",
}
CATEGORY_TITLES = {
    "statement": "Changed statement text",
    "applicability": "Changed applicability",
    "class": "Changed force or class treatment",
    "effective": "Changed effective dates",
    "moved": "Moved to another process, bucket, subset, theme or family",
    "changelog": "Changed changelog entries only",
    "other": "Other changed fields",
    "order": "Same entries in a different order",
}
SECTION_TITLES = {
    "definitions": "Definitions (FRD)",
    "rules": "Rules (FRR)",
    "indicators": "Key Security Indicators (KSI)",
    "controls": "Controls (CTL)",
    "scopes": "Effective dates and subset applicability",
}
# Every field of a record is compared. FIELDS only sets the order they are reported in;
# fields not named here follow in alphabetical order.
FIELDS = {
    "definitions": ["term", "statement", "note", "notes", "alts", "reference", "reference_url", "updated"],
    "rules": ["name", "statement", "following_information", "following_information_bullets",
              "force", "varies_by_class", "affects", "timeframe", "notification", "controls",
              "artifacts", "note", "notes", "updated"],
    "indicators": ["name", "statement", "force", "varies_by_class", "controls", "updated"],
    "controls": ["guidance", "varies_by_class", "assess_yearly_by_class", "parameters", "updated"],
    "scopes": ["effective", "applicability", "name", "description"],
}
# Where a record sits in the file. A record that keeps its identifier but changes one of
# these has moved, and that is reported as a change of its own.
POSITION = {
    "definitions": ["bucket"],
    "rules": ["process", "bucket", "subset"],
    "indicators": ["theme"],
    "controls": ["family"],
    "scopes": [],
}
# The ONLY fields that are not compared under their own name, and why.
IGNORED = {
    "path": "follows from the record's position, which is compared (see POSITION)",
    "definition": "definitions only: compared and shown as `statement`",
    "timeframe_type": "rules only: compared and shown together as `timeframe`",
    "timeframe_num": "rules only: compared and shown together as `timeframe`",
    "timeframe_num_min": "rules only: compared and shown together as `timeframe`",
    "timeframe_num_max": "rules only: compared and shown together as `timeframe`",
}
IGNORED_IN = {
    "definitions": ["path", "definition"],
    "rules": ["path", "timeframe_type", "timeframe_num", "timeframe_num_min", "timeframe_num_max"],
    "indicators": ["path"],
    "controls": ["path"],
    "scopes": ["path"],
}
RECORD_SECTIONS = ("FRD", "FRR", "KSI", "CTL")


class RulesError(Exception):
    """A release could not be fetched, read or compared."""


# --- reading a release ---------------------------------------------------------------


def tag_order(tag: str) -> tuple:
    """Sort key for release tags: the newest release has the largest key.

    `CRnn.vNN` is FedRAMP's current format and is ordered by baseline, then version.
    The dated format (`2026.11.02.01`) is the earlier one ("historical dated versions
    retain their original tags"), so every dated tag sorts below every CR tag.
    """
    if tag.startswith("CR"):
        baseline, version = tag[2:].split(".v")
        return (1, int(baseline), int(version), 0, 0)
    return (0, *(int(part) for part in tag.split(".")))


def release_label(doc: dict) -> str:
    info = doc.get("info", {})
    baseline = (info.get("meta") or {}).get("baseline")
    version = str(info.get("version", "?"))
    return f"{baseline}.v{version}" if baseline else version


def _timeframe(record: dict):
    keys = ("timeframe_type", "timeframe_num", "timeframe_num_min", "timeframe_num_max")
    found = {key: record[key] for key in keys if key in record}
    return found or None


def _map(value) -> dict:
    """`value` if it is a JSON object, otherwise nothing to walk into."""
    return value if isinstance(value, dict) else {}


def _record(value) -> dict:
    return dict(value) if isinstance(value, dict) else {"value": value}


def _flatten(doc: dict) -> tuple:
    """({section: {identifier: record}}, duplicates). An identifier that appears twice
    in a section is kept once (the last one) and listed in `duplicates`."""
    out = {name: {} for name in SECTION_TITLES}
    duplicates = []

    def put(section: str, identifier: str, record: dict) -> None:
        if identifier in out[section]:
            duplicates.append({"section": section, "id": identifier,
                               "paths": [out[section][identifier]["path"], record["path"]]})
        out[section][identifier] = record

    def scope(identifier: str, path: str, info: dict) -> None:
        if "effective" in info:
            put("scopes", identifier + ".effective", {"path": path + ".effective", "effective": info["effective"]})
        for subset, body in _map(info.get("subsets")).items():
            body = _record(body)
            put("scopes", f"{identifier}.subsets.{subset}", {
                "name": body.get("name"), "description": body.get("description"),
                "applicability": body.get("applicability"), **body, "path": f"{path}.subsets.{subset}",
            })

    frd = _map(doc.get("FRD"))
    scope("FRD", ".FRD.info", _map(frd.get("info")))
    for bucket, items in _map(frd.get("data")).items():
        for identifier, record in _map(items).items():
            record = _record(record)
            put("definitions", identifier, {
                **record, "statement": record.get("definition"), "bucket": bucket,
                "path": f'.FRD.data.{bucket}["{identifier}"]',
            })
    for process, body in _map(doc.get("FRR")).items():
        body = _map(body)
        info = _map(body.get("info"))
        scope(f"FRR.{process}", f".FRR.{process}.info", info)
        for bucket in ("20x", "rev5"):
            if isinstance(info.get(bucket), dict):
                scope(f"FRR.{process}.{bucket}", f".FRR.{process}.info.{bucket}", info[bucket])
        for bucket, subsets in _map(body.get("data")).items():
            for subset, rules in _map(subsets).items():
                for identifier, record in _map(rules).items():
                    record = _record(record)
                    put("rules", identifier, {
                        **record, "timeframe": _timeframe(record),
                        "process": process, "bucket": bucket, "subset": subset,
                        "path": f'.FRR.{process}.data.{bucket}.{subset}["{identifier}"]',
                    })
    for theme, body in _map(doc.get("KSI")).items():
        for identifier, record in _map(_map(body).get("indicators")).items():
            put("indicators", identifier, {
                **_record(record), "theme": theme, "path": f'.KSI.{theme}.indicators["{identifier}"]',
            })
    for family, controls in _map(doc.get("CTL")).items():
        for identifier, record in _map(controls).items():
            put("controls", identifier, {
                **_record(record), "family": family, "path": f'.CTL.{family}["{identifier}"]',
            })
    return out, duplicates


def flatten(doc: dict) -> dict:
    """{section: {identifier: record}} for one release. Every record carries `path`,
    the JSON path FedRAMP's own guidance says to cite a rule by, and the names of the
    containers it sits in (process, bucket, subset, theme or family)."""
    return _flatten(doc)[0]


# --- what lies outside the records -----------------------------------------------------


def _without_scopes(info):
    """A process's `info` without the parts the scopes section already compares."""
    if not isinstance(info, dict):
        return info
    out = {key: value for key, value in info.items() if key not in ("effective", "subsets")}
    for bucket in ("20x", "rev5"):
        if isinstance(out.get(bucket), dict):
            out[bucket] = {key: value for key, value in out[bucket].items() if key not in ("effective", "subsets")}
    return out


def outline(doc: dict) -> dict:
    """The release with every record taken out: `info`, each process's and theme's own
    fields, and any top-level section this script does not know. `flatten` and
    `outline` together cover the whole file."""
    out = {}
    for key, value in doc.items():
        if key not in RECORD_SECTIONS or not isinstance(value, dict):
            out[key] = value
        elif key == "FRD":
            out[key] = {name: item for name, item in value.items() if name != "data"}
            if "info" in value:
                out[key]["info"] = _without_scopes(value["info"])
            leftovers = {b: items for b, items in _map(value.get("data")).items() if not isinstance(items, dict)}
            if leftovers or ("data" in value and not isinstance(value["data"], dict)):
                out[key]["data"] = leftovers or value["data"]
        elif key == "FRR":
            out[key] = {}
            for process, body in value.items():
                if not isinstance(body, dict):
                    out[key][process] = body
                    continue
                out[key][process] = {name: item for name, item in body.items() if name != "data"}
                if "info" in body:
                    out[key][process]["info"] = _without_scopes(body["info"])
        elif key == "KSI":
            out[key] = {theme: ({name: item for name, item in body.items() if name != "indicators"}
                                if isinstance(body, dict) else body) for theme, body in value.items()}
        else:
            out[key] = {family: ({} if isinstance(controls, dict) else controls) for family, controls in value.items()}
    return out


def containers(doc: dict) -> dict:
    """{path: number of records} for every container that holds records."""
    out = {}
    for bucket, items in _map(_map(doc.get("FRD")).get("data")).items():
        out[f".FRD.data.{bucket}"] = len(_map(items))
    for process, body in _map(doc.get("FRR")).items():
        total = 0
        for bucket, subsets in _map(_map(body).get("data")).items():
            in_bucket = 0
            for subset, rules in _map(subsets).items():
                out[f".FRR.{process}.data.{bucket}.{subset}"] = len(_map(rules))
                in_bucket += len(_map(rules))
            out[f".FRR.{process}.data.{bucket}"] = in_bucket
            total += in_bucket
        out[f".FRR.{process}"] = total
    for theme, body in _map(doc.get("KSI")).items():
        out[f".KSI.{theme}"] = len(_map(_map(body).get("indicators")))
    for family, controls in _map(doc.get("CTL")).items():
        out[f".CTL.{family}"] = len(_map(controls))
    return out


def document_changes(old_doc: dict, new_doc: dict) -> list:
    """Everything that differs outside the records: [{'path', 'change', 'old', 'new'}].

    First the containers of records that were added or removed (a process, bucket,
    subset, theme or family), with how many records each holds; then every other
    difference, by JSON path. `change` is added, removed, changed or order only.
    """
    old_boxes, new_boxes = containers(old_doc), containers(new_doc)
    boxes = []
    for path in sorted(set(old_boxes) ^ set(new_boxes)):
        if any(path.startswith(done["path"] + ".") for done in boxes):
            continue                                  # its parent is already listed
        added = path in new_boxes
        count = (new_boxes if added else old_boxes)[path]
        text = f"{count} record(s)"
        boxes.append({"path": path, "change": "added" if added else "removed",
                      "old": None if added else text, "new": text if added else None,
                      "container": True, "records": count})
    rest = wc.tree_changes(outline(old_doc), outline(new_doc))
    covered = [box["path"] for box in boxes]
    rest = [row for row in rest
            if not any(row["path"] == path or row["path"].startswith(path + ".") for path in covered)]
    return boxes + rest


def text_of(record: dict) -> str:
    """The words a reader would call 'the rule': the common statement, or the per-class
    statements when the rule has no common one."""
    for key in ("statement", "term"):
        if isinstance(record.get(key), str) and record[key].strip():
            return record[key]
    by_class = record.get("varies_by_class") or {}
    parts = [f"[{name}] {body['statement']}" for name, body in sorted(by_class.items())
             if isinstance(body, dict) and body.get("statement")]
    if parts:
        return " ".join(parts)
    guidance = record.get("guidance")
    if isinstance(guidance, list) and guidance:
        return " ".join(str(item) for item in guidance)
    return record.get("name") or ""


# --- fetching -----------------------------------------------------------------------


def folder(tag: str, releases: Path = RELEASES) -> Path:
    if not RELEASE_TAG.match(tag):
        raise RulesError(f"'{tag}' is not a dated release tag (expected CR26.v33 or 2026.11.02.01)")
    return Path(releases) / tag


def load_release(tag: str, releases: Path = RELEASES) -> dict:
    return read_release(tag, releases)[0]


def read_release(tag: str, releases: Path = RELEASES) -> tuple:
    """(document, repeated_keys) for a downloaded release."""
    path = folder(tag, releases) / DATA_FILE
    if not path.is_file():
        raise RulesError(f"release {tag} is not downloaded: run `rules_diff fetch {tag}`")
    try:
        doc, repeated = wc.read_json_strict(path)
    except ValueError as error:
        raise RulesError(f"release {tag}: {DATA_FILE} is not valid JSON ({error})") from None
    if not isinstance(doc, dict):
        raise RulesError(f"release {tag}: {DATA_FILE} does not hold a JSON object")
    return doc, repeated


def release_errors(tag: str, doc: dict, repeated: list) -> list:
    """Plain sentences for what makes a comparison of this release unreliable: a key
    that appears twice in one JSON object, or an identifier that appears twice."""
    errors = [f"release {tag}: the key `{entry['key']}` appears {entry['times']} times inside one JSON "
              "object; only the last one was read, so the others were not compared"
              for entry in repeated]
    for entry in _flatten(doc)[1]:
        errors.append(f"release {tag}: the identifier `{entry['id']}` appears twice, at {entry['paths'][0]} "
                      f"and at {entry['paths'][1]}; only the second was compared")
    return errors


def check_schema(tag: str, releases: Path = RELEASES) -> dict:
    base = folder(tag, releases)
    if not (base / SCHEMA_FILE).is_file():
        return {"checked": False, "problems": [], "unchecked": [], "note": "no schema file for this release"}
    problems, unchecked = validate(wc.load_json(base / DATA_FILE), wc.load_json(base / SCHEMA_FILE))
    return {"checked": True, "problems": problems, "unchecked": unchecked}


def fetch(tag: str, allowed_hosts: list, releases: Path = RELEASES, refresh: bool = False,
          open_url=None, sleep=None, now: datetime.datetime | None = None) -> dict:
    """Download one release's JSON and schema, check it, and write manifest.json.

    A release already on disk is left alone unless `refresh` is set. On refresh, bytes
    that differ from the first download are saved beside it as `<name>.refetched` and
    reported: the tag served something else, and the user should know. Every such
    change stays in `bytes_changed_at_tag` from then on, also after the tag serves
    the first bytes again. A release whose tag holds no schema file (HTTP 404) is
    recorded without one, and its schema check says "not checked".
    """
    base = folder(tag, releases)
    manifest_path = base / "manifest.json"
    if manifest_path.is_file() and not refresh:
        return wc.load_json(manifest_path)
    stamp = (now or datetime.datetime.now(datetime.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    previous = wc.load_json(manifest_path) if manifest_path.is_file() else None
    files, changed = {}, list((previous or {}).get("bytes_changed_at_tag") or [])
    for name, repo_path in SOURCES.items():
        url = f"{REPO_RAW}/{tag}/{repo_path}"
        target = base / name
        if previous and name in previous["files"] and target.is_file():
            got = wc.download(url, base / (name + ".refetched"), allowed_hosts, open_url=open_url, sleep=sleep)
            if got["sha256"] == previous["files"][name]["sha256"]:
                (base / (name + ".refetched")).unlink()
            else:
                seen = {"file": name, "was": previous["files"][name]["sha256"], "now": got["sha256"]}
                if seen not in changed:
                    changed.append(seen)
            files[name] = previous["files"][name]
            continue
        try:
            got = wc.download(url, target, allowed_hosts, open_url=open_url, sleep=sleep)
        except wf.WatchError as error:
            if name == SCHEMA_FILE and getattr(error, "http_status", None) == 404:
                continue                # this release has no schema file: `check_schema` says so
            raise
        files[name] = {"url": url, "sha256": got["sha256"], "bytes": got["bytes"], "retrieved_at": stamp}
    try:
        doc = wc.load_json(base / DATA_FILE)
        if not isinstance(doc, dict):
            raise ValueError("not a JSON object")
    except ValueError as error:
        # Not a rules file (an error page, a truncated download). Do not leave it lying
        # in the release folder where a later run would take it for the release.
        (base / DATA_FILE).rename(base / (DATA_FILE + ".not-json"))
        raise RulesError(f"the file served for {tag} is not the rules JSON ({error}); it was set aside as "
                         f"{DATA_FILE}.not-json and nothing was recorded") from None
    manifest = {
        "tag": tag,
        "label_in_file": release_label(doc),
        "last_updated": doc.get("info", {}).get("last_updated"),
        "files": files,
        "schema_check": check_schema(tag, releases),
        "bytes_changed_at_tag": changed,
        "checked_at": stamp,
    }
    wf.write_whole(manifest_path, json.dumps(manifest, indent=2) + "\n")
    return manifest


def fetch_related(tag: str, allowed_hosts: list, releases: Path = RELEASES, refresh: bool = False,
                  open_url=None, sleep=None, now: datetime.datetime | None = None) -> dict:
    """Download the provider profiles and the definitions file for a release that is
    already on disk, and record them in its manifest under `related`.

    The files come from fedramp.gov's Latest Rules page, which serves one release: the
    latest. Every file must report the same release as the complete rules on disk, and
    the same `last_updated`; each profile must say it covers its own type and class.
    If any file disagrees the whole set is refused: nothing is kept, nothing is
    recorded, and the error says which file reported what.

    Files already recorded are left alone unless `refresh` is set. On refresh, bytes
    that differ from the first download are saved beside it as `<name>.refetched` and
    listed under `bytes_changed`.
    """
    base = folder(tag, releases)
    manifest_path = base / "manifest.json"
    if not manifest_path.is_file():
        raise RulesError(f"release {tag} is not downloaded: run `rules_diff fetch {tag}` first")
    manifest = wc.load_json(manifest_path)
    previous = manifest.get("related")
    if previous and not refresh:
        return manifest
    stamp = (now or datetime.datetime.now(datetime.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    incoming = base / "incoming"
    shutil.rmtree(incoming, ignore_errors=True)
    identity = {f"{DATA_FILE} (on disk)": rr.release_of(load_release(tag, releases))}
    got = {}
    try:
        for rel, name in RELATED.items():
            url = f"{SITE_LATEST}/{name}"
            saved = wc.download(url, incoming / rel, allowed_hosts, open_url=open_url, sleep=sleep)
            try:
                doc, repeated = wc.read_json_strict(incoming / rel)
                if not isinstance(doc, dict):
                    raise ValueError("not a JSON object")
            except ValueError as error:
                raise RulesError(f"the related downloads were refused and nothing was recorded: "
                                 f"{url} did not return a rules file ({error})") from None
            identity[rel] = rr.release_of(doc)
            got[rel] = {"url": url, "sha256": saved["sha256"], "bytes": saved["bytes"], "retrieved_at": stamp,
                        "release": identity[rel]["release"], "last_updated": identity[rel]["last_updated"],
                        "profiles": identity[rel]["profiles"],
                        "repeated_keys": [entry["key"] for entry in repeated]}
        problems = rr.same_release(identity)
        if identity[f"{DATA_FILE} (on disk)"]["release"] != tag:
            problems.append(f"the complete rules on disk report {identity[f'{DATA_FILE} (on disk)']['release']}, "
                            f"not {tag}")
        for (kind, cls), name in PROFILE_FILES.items():
            if rr.profile_covers(identity["profiles/" + name], kind, cls) is False:
                problems.append(f"{name} says it covers {identity['profiles/' + name]['profiles']}, "
                                f"not {kind} class {cls.upper()}")
        for rel, entry in got.items():
            if entry["repeated_keys"]:
                problems.append(f"{rel} repeats the key(s) {entry['repeated_keys']} inside one JSON object")
        if problems:
            raise RulesError(
                "the related downloads were refused and nothing was recorded: " + "; ".join(problems)
                + f". fedramp.gov serves these files for its latest release only ({SITE_LATEST}/), so they "
                f"can be stored with {tag} only while {tag} is the latest release.")
        files, changed = {}, []
        for rel, entry in got.items():
            target = base / rel
            earlier = (previous or {}).get("files", {}).get(rel)
            if earlier and target.is_file():
                if entry["sha256"] != earlier["sha256"]:
                    target.with_name(target.name + ".refetched").write_bytes((incoming / rel).read_bytes())
                    changed.append({"file": rel, "was": earlier["sha256"], "now": entry["sha256"]})
                files[rel] = earlier
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            (incoming / rel).replace(target)
            files[rel] = entry
    finally:
        shutil.rmtree(incoming, ignore_errors=True)
    manifest["related"] = {
        "source_page": LATEST_PAGE,
        "release": tag,
        "last_updated": identity[f"{DATA_FILE} (on disk)"]["last_updated"],
        "files": files,
        "bytes_changed": changed,
        "crosscheck": crosscheck(tag, releases),
        "checked_at": stamp,
    }
    wf.write_whole(manifest_path, json.dumps(manifest, indent=2) + "\n")
    return manifest


_HELPER_KEYS = ("path", "process", "bucket", "subset", "timeframe", "theme", "family")


def crosscheck(tag: str, releases: Path = RELEASES) -> dict:
    """Compare each downloaded provider profile with this project's own reading of the
    complete rules for that type and class.

    FedRAMP's exporter decides which rules go into a profile and resolves the class
    overrides. `rules_read` does the same from the complete rules (subset
    applicability, `varies_by_class.<class>.applicable`, whole-field overrides). If the
    two agree for every profile, a lookup in the complete rules can be trusted to say
    what a profile would. Where they differ, the difference is listed and lookups for
    that type and class say so. Also checks the definitions file against the complete
    rules' own definitions."""
    base = folder(tag, releases)
    complete = load_release(tag, releases)
    flat = flatten(complete)
    out = {"profiles": {}, "agrees": True}
    for (kind, cls), name in PROFILE_FILES.items():
        path = base / "profiles" / name
        if not path.is_file():
            out["profiles"][f"{kind}-{cls}"] = {"checked": False, "note": "profile not downloaded"}
            out["agrees"] = False
            continue
        theirs = flatten(wc.load_json(path))["rules"]
        mine = {identifier for identifier, record in flat["rules"].items()
                if rr.applies(complete, record, kind, cls, party="Providers")["applies"] is not False}
        fields = []
        for identifier in sorted(mine & set(theirs)):
            merged, _ = rr.for_class(flat["rules"][identifier], cls)
            ours = {key: value for key, value in merged.items() if key not in _HELPER_KEYS + ("varies_by_class",)}
            other = {key: value for key, value in theirs[identifier].items() if key not in _HELPER_KEYS}
            differing = sorted(key for key in set(ours) | set(other) if ours.get(key) != other.get(key))
            if differing or flat["rules"][identifier]["path"] != theirs[identifier]["path"]:
                fields.append({"id": identifier, "fields": differing})
        row = {"checked": True, "rules_in_profile": len(theirs),
               "only_in_profile": sorted(set(theirs) - mine), "only_by_our_reading": sorted(mine - set(theirs)),
               "fields_that_differ": fields}
        row["agrees"] = not (row["only_in_profile"] or row["only_by_our_reading"] or fields)
        out["profiles"][f"{kind}-{cls}"] = row
        out["agrees"] = out["agrees"] and row["agrees"]
    definitions = base / "definitions" / DEFINITIONS_FILE
    if definitions.is_file():
        out["definitions_match_complete_rules"] = wc.load_json(definitions).get("FRD") == complete.get("FRD")
        out["agrees"] = out["agrees"] and out["definitions_match_complete_rules"]
    return out


def _get_live(name: str, allowed_hosts: list, open_url=None, sleep=None) -> dict:
    """One file from the Latest Rules downloads, fetched now and held in memory."""
    url = f"{SITE_LATEST}/{name}"
    kwargs = {"open_url": open_url}
    if sleep is not None:
        kwargs["sleep"] = sleep
    body = wf.http_get(url, allowed_hosts, **kwargs)["body"]
    doc, repeated = wc.parse_json_strict(body)
    if not isinstance(doc, dict):
        raise ValueError(f"{url} did not return a JSON object")
    if repeated:
        raise ValueError(f"{url} repeats the key(s) {[entry['key'] for entry in repeated]} inside one JSON object")
    return {"name": name, "url": url, "sha256": wc.sha256_bytes(body), "doc": doc, "release": rr.release_of(doc)}


def _find(doc: dict, identifier: str):
    for section, records in flatten(doc).items():
        if section != "scopes" and identifier in records:
            return section, records[identifier]
    return None, None


def _against_the_pin(pin: dict, served: dict, release: str) -> tuple:
    """(reason, note) for the complete rules as served now, against a pin of the same
    release. A reason when their bytes are not the pinned ones: the release label is
    the file's own word, the hash is not. A note when the pin records no hash to
    compare with. fedramp.gov serves the bytes of the release tag, which is where the
    pinned copy came from (watch/FEDRAMP_AGENT_GUIDE_NOTES.md)."""
    files = pin.get("files") if isinstance(pin, dict) else None
    recorded = files.get(DATA_FILE) if isinstance(files, dict) else None
    if not recorded:
        return None, (f"The pin for {release} records no hash for {DATA_FILE}, so its bytes could not be "
                      f"compared with the pinned copy: pin again with `rules_diff pin {release}`.")
    if recorded != served["sha256"]:
        return (f"{DATA_FILE} as served now is not the file that was pinned for {release}: it reports the "
                f"same release and has other bytes ({served['sha256']}, pinned {recorded}); the user must "
                "review before it is cited"), None
    return None, None


PREVIEW_BASIS = "preview of the live release (no release is pinned)"
PINNED_BASIS = "pinned baseline"


def lookup(identifier: str, allowed_hosts: list, cert_type: str | None = None, cls: str | None = None,
           path: str | None = None, party: str | None = None, as_of: datetime.date | None = None,
           releases: Path = RELEASES, pins: Path = wc.PINS,
           open_url=None, sleep=None, now: datetime.datetime | None = None) -> dict:
    """One record, read the way FedRAMP's agent guide says, from files fetched in this call.

    File: the provider profile when the certification type and class are both given
    and FedRAMP publishes one; otherwise the complete rules, read for applicability,
    class overrides and effective dates. Definitions: the definitions file of the same
    release. `usable` is false, with the reason, when a fetch fails, the files do not
    belong to one release, or a pinned release exists and what fedramp.gov serves is
    not it (by release or by bytes: the complete rules against the pin's own hash, a
    profile or the definitions against the copy recorded by `related`).

    With no pin the record is still usable: it was fetched now from fedramp.gov and its
    release is read from the file. The output says no release is pinned.
    """
    stamp = (now or datetime.datetime.now(datetime.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    kind = cert_type.lower() if cert_type else None
    klass = cls.lower() if cls else None
    notes = []
    profile = PROFILE_FILES.get((kind, klass)) if kind and klass else None
    if kind and klass and profile is None:
        notes.append(f"FedRAMP publishes no provider profile for {cert_type} Class {cls.upper()}; "
                     "the complete rules were read instead.")
    if party and party.lower() not in ("provider", "providers") and profile:
        notes.append(f"The question is about {party}, not a provider; the complete rules were read "
                     "instead of the provider profile.")
        profile = None
    asked = {"certification_type": cert_type, "class": cls, "path": path, "party": party,
             "as_of": as_of.isoformat() if as_of else None}
    out = {"usable": False, "id": identifier, "asked": asked, "retrieved_at": stamp}
    try:
        main = _get_live(profile or DATA_FILE, allowed_hosts, open_url, sleep)
        definitions = _get_live(DEFINITIONS_FILE, allowed_hosts, open_url, sleep)
        used = [main, definitions]
        problems = rr.same_release({item["name"]: item["release"] for item in used})
        if profile and not problems and rr.profile_covers(main["release"], kind, klass) is False:
            problems.append(f"{profile} says it covers {main['release']['profiles']}, not {kind} class {klass}")
        if problems:
            return {**out, "reason": "the files fedramp.gov served cannot be used together: " + "; ".join(problems)}
        release = main["release"]["release"]
        section, record = _find(main["doc"], identifier)
        source = main
        if record is None and profile:
            complete = _get_live(DATA_FILE, allowed_hosts, open_url, sleep)
            used.append(complete)
            problems = rr.same_release({item["name"]: item["release"] for item in used})
            if problems:
                return {**out, "reason": "the files fedramp.gov served cannot be used together: " + "; ".join(problems)}
            section, record = _find(complete["doc"], identifier)
            source = complete
            if record is not None:
                notes.append(f"{identifier} is not in the provider profile for {cert_type} Class {cls.upper()} "
                             f"({profile}): FedRAMP's exporter did not select it for that profile. It was read "
                             "from the complete rules; see `applicability` for why it does not apply.")
    except (wf.WatchError, ValueError) as error:
        return {**out, "reason": f"the rules could not be fetched in this run: {error}"}
    out.update({"release": release, "last_updated": main["release"]["last_updated"]})

    pin = wc.pinned(PIN_KIND, pins)
    recorded = {}
    try:
        recorded = (wc.load_json(folder(release, releases) / "manifest.json").get("related") or {})
    except (OSError, ValueError, RulesError):
        recorded = {}
    if pin is None:
        out["pin_status"] = "no release is pinned"
        out["basis"] = PREVIEW_BASIS
        notes.append(f"No FedRAMP rules release is pinned. {release} is what fedramp.gov served in this "
                     "run, so this is a preview, not a reading of an approved baseline: anything resting "
                     "on it waits on the user's confirmation. Pinning a release is the user's decision.")
    else:
        pinned_tag = pin.get("release") if isinstance(pin, dict) else None
        if pinned_tag != release:
            return {**out, "pinned_release": pinned_tag,
                    "reason": f"fedramp.gov now serves {release}; the pinned release is {pinned_tag}. The user must "
                              f"review {release} before it is cited. `rules_diff show {identifier}` still reads "
                              f"the complete rules of the pinned release."}
        for item in used:
            if item["name"] == DATA_FILE:
                reason, note = _against_the_pin(pin, item, release)
                if reason:
                    return {**out, "pinned_release": pinned_tag, "reason": reason}
                notes += [note] if note else []
        out["pin_status"] = f"matches the pinned release {pinned_tag}"
        out["basis"] = PINNED_BASIS
        on_record = recorded.get("files") or {}
        for item in used:
            if item["name"] == DATA_FILE:
                continue          # compared with the pin's own hash above
            rel = ("definitions/" if item["name"] == DEFINITIONS_FILE else "profiles/") + item["name"]
            if rel not in on_record:
                notes.append(f"No copy of {item['name']} was recorded for {release}, so its bytes could not be "
                             f"compared: run `rules_diff related {release}`.")
            elif on_record[rel]["sha256"] != item["sha256"]:
                return {**out, "reason": f"{item['name']} as served now differs from the copy recorded for "
                                         f"{release} on {on_record[rel]['retrieved_at'][:10]}; the user must review "
                                         "before it is cited"}
    if record is None:
        return {**out, "reason": f"{identifier} is not in release {release}"}

    merged, replaced = rr.for_class(record, klass)
    applicability = rr.applies(source["doc"], record, kind, klass, path, party)
    if applicability["applies"] is False:
        failed = [row for row in applicability["checked"] if row["met"] is False]
        notes.append("This rule does NOT apply to the party asked about: " + "; ".join(
            row.get("override") or f"{row['condition']} {row['given']} is not among {row['record_allows']}"
            for row in failed) + ".")
    resolved = rr.definitions_for(merged, definitions["doc"])
    json_path = rr.dotted_path(record["path"])
    check = (recorded.get("crosscheck") or {}).get("profiles", {}).get(f"{kind}-{klass}") if kind and klass else None
    if source["name"] == DATA_FILE and check and check.get("checked") and not check.get("agrees"):
        notes.append(f"This project's reading of the complete rules did not match FedRAMP's own profile for "
                     f"{cert_type} Class {cls.upper()} when {release} was downloaded; treat `applicability` and "
                     "class overrides here with care and say so.")
    if klass is None and rr.classes_that_differ(record):
        notes.append("This rule does not read the same for every class (see `differs_by_class`). No class was "
                     "given, so `text` and `force` are the common wording only.")
    # With a class given, the record is shown as it reads for that class: the per-class
    # entries of other classes are left out so they cannot be mistaken for it.
    record_out = {key: value for key, value in merged.items()
                  if key not in _HELPER_KEYS and not (klass and key == "varies_by_class")}
    out.update({
        "usable": True, "source_id": REGISTRY_ID, "tier": REGISTRY_TIER,
        "section": section, "file": source["name"], "url": source["url"],
        "sha256": source["sha256"], "from_profile": source["name"] != DATA_FILE,
        "source_version": f"{release} (last_updated {main['release']['last_updated']})",
        "json_path": json_path, "jq_path": record["path"],
        "name": merged.get("name"), "text": text_of(merged), "force": merged.get("force"),
        "affects": merged.get("affects"), "record": record_out,
        "class_fields_replaced": replaced, "differs_by_class": rr.classes_that_differ(record) if klass is None else {},
        "applicability": applicability,
        "effective": rr.effective(source["doc"], record, kind, as_of),
        "definitions": resolved["definitions"], "terms_not_defined": resolved["not_found"],
        "definitions_file": {"name": definitions["name"], "url": definitions["url"], "sha256": definitions["sha256"],
                             "release": definitions["release"]["release"]},
        "cite_as": rr.cite(release, main["release"]["last_updated"], identifier, json_path, source["name"], stamp[:10]),
        "notes": notes,
    })
    return out


# Fields of a rule record that are shown elsewhere in the saved text or are identifiers,
# not sentences.
_NOT_PROSE = {"name", "statement", "force", "affects", "related", "controls", "terms",
              "timeframe_type", "timeframe_num", "timeframe_num_min", "timeframe_num_max",
              "id", "fka", "fkas"}


def record_text(found: dict) -> str:
    """A usable lookup as plain text: FedRAMP's own words for the record, its
    conditions and its defined terms, under the citation. This is the saved page a
    quote is checked against and the only file the independent verifier is given. It
    holds no verdict and no reading of the claim."""
    record = found["record"]
    lines = [f"FedRAMP rules record {found['id']}",
             f"Citation: {found['cite_as']}",
             f"URL: {found['url']}",
             f"Retrieved at: {found['retrieved_at']}",
             f"Release: {found['source_version']}",
             f"File sha256: {found['sha256']}",
             f"Read for: {json.dumps(found['asked'])}",
             "", f"Name: {record.get('name')}", f"Force: {record.get('force')}",
             f"Affects: {', '.join(record.get('affects') or [])}", "", "Statement:", found["text"]]
    shown = ["following_information", "following_information_bullets", "note", "notes", "examples"]
    # Any other words the record carries (a `danger` line, for one) are FedRAMP's words
    # too: a reader given only this file must see them.
    shown += [key for key, value in record.items()
              if key not in shown and key not in _NOT_PROSE
              and (isinstance(value, str) or (isinstance(value, list) and value
                                              and all(isinstance(item, str) for item in value)))]
    for key in shown:
        value = record.get(key)
        if value:
            lines += ["", key.replace("_", " ").capitalize() + ":"]
            lines += [f"- {item}" for item in value] if isinstance(value, list) else [str(value)]
    for key in ("timeframe_type", "timeframe_num", "timeframe_num_min", "timeframe_num_max"):
        if key in record:
            lines.append(f"{key}: {record[key]}")
    if found["class_fields_replaced"]:
        lines += ["", "Fields that read differently for this class: " + ", ".join(found["class_fields_replaced"])]
    if found["differs_by_class"]:
        lines += ["", "This rule reads differently by class: " + json.dumps(found["differs_by_class"])]
    lines += ["", "Everything above the next line is FedRAMP's wording. The applicability and "
                  "date-reached entries below were worked out by this tool from the record's own fields.",
              "", "Applicability (subset " + str((found["applicability"].get("subset") or {}).get("id")) + "):",
              json.dumps(found["applicability"], indent=1, ensure_ascii=False),
              "", "Effective dates of the process:", json.dumps(found["effective"], indent=1, ensure_ascii=False),
              "", f"Defined terms, from {found['definitions_file']['name']} of release "
                  f"{found['definitions_file']['release']}:"]
    for term in found["definitions"]:
        lines += [f"- {term['term']} ({term['id']}, {term['path']}; {term['found_by']}):", f"  {term['definition']}"]
    if found["terms_not_defined"]:
        lines.append("Terms the record lists that the definitions file does not define: "
                     + ", ".join(found["terms_not_defined"]))
    for note in found["notes"]:
        lines += ["", "Note: " + note]
    return "\n".join(lines) + "\n"


def find(text: str, allowed_hosts: list, cert_type: str | None = None, cls: str | None = None,
         limit: int = 5, open_url=None, sleep=None) -> dict:
    """Records whose words overlap a sentence, from the file fetched now. Finding only:
    look each candidate up with lookup() before relying on it."""
    kind, klass = (cert_type or "").lower() or None, (cls or "").lower() or None
    name = PROFILE_FILES.get((kind, klass)) or DATA_FILE
    try:
        got = _get_live(name, allowed_hosts, open_url, sleep)
    except (wf.WatchError, ValueError) as error:
        return {"usable": False, "reason": f"the rules could not be fetched in this run: {error}"}
    return {"usable": True, "file": name, "release": got["release"]["release"],
            "candidates": rr.search(flatten(got["doc"]), text, limit)}


def term(phrase: str, allowed_hosts: list, limit: int = 5, pins: Path = wc.PINS,
         open_url=None, sleep=None, now: datetime.datetime | None = None) -> dict:
    """Whether the Consolidated Rules define or use a term, from files fetched now.
    When the term is absent, the closest defined terms are listed with identifiers."""
    stamp = (now or datetime.datetime.now(datetime.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = {"usable": False, "phrase": phrase, "retrieved_at": stamp}
    try:
        rules = _get_live(DATA_FILE, allowed_hosts, open_url, sleep)
        definitions = _get_live(DEFINITIONS_FILE, allowed_hosts, open_url, sleep)
    except (wf.WatchError, ValueError) as error:
        return {**out, "reason": f"the rules could not be fetched in this run: {error}"}
    problems = rr.same_release({item["name"]: item["release"] for item in (rules, definitions)})
    if problems:
        return {**out, "reason": "the files fedramp.gov served cannot be used together: " + "; ".join(problems)}
    release = rules["release"]["release"]
    pin = wc.pinned(PIN_KIND, pins)
    notes = []
    if pin is None:
        notes.append(f"No FedRAMP rules release is pinned. {release} is what fedramp.gov served in this "
                     "run. Pinning a release is the user's decision.")
    elif pin.get("release") != release:
        return {**out, "pinned_release": pin.get("release"),
                "reason": f"fedramp.gov now serves {release}; the pinned release is {pin.get('release')}. "
                          f"The user must review {release} before it is cited."}
    else:
        reason, note = _against_the_pin(pin, rules, release)
        if reason:
            return {**out, "pinned_release": release, "reason": reason}
        notes += [note] if note else []
    found = rr.term_lookup(phrase, definitions["doc"], flatten(rules["doc"]), limit)
    last_updated = rules["release"].get("last_updated")
    return {
        **out, "usable": True, "source_id": "fedramp-latest-rules", "tier": "T2",
        "release": release, "last_updated": last_updated,
        "source_version": f"{release} (last_updated {last_updated})",
        "pin_status": "no release is pinned" if pin is None else f"matches the pinned release {release}",
        "files": [{"name": item["name"], "url": item["url"], "sha256": item["sha256"]}
                  for item in (definitions, rules)],
        "url": definitions["url"],
        "is_defined": found["defined"] is not None,
        "is_used_in_the_rules": found["used_in_count"] > 0,
        **found,
        "notes": notes,
    }


def term_text(found: dict) -> str:
    """A usable term lookup as plain text: FedRAMP's definitions, for quoting."""
    lines = [f"FedRAMP terminology check: \"{found['phrase']}\"",
             f"URL: {found['url']}", f"Retrieved at: {found['retrieved_at']}",
             f"Release: {found['source_version']}", ""]
    if found["defined"]:
        item = found["defined"]
        lines += [f"Defined term: {item['term']} ({item['id']}, {item['path']})", str(item["definition"]), ""]
    else:
        lines += ["The definitions file of this release defines no term with this name.", ""]
    lines.append(f"Records of the complete rules that use the phrase as written: {found['used_in_count']}")
    lines += [f"- {row['id']} ({row['path']}): {row['statement']}" for row in found["used_in"]]
    lines += ["", "Closest defined terms:"]
    for item in found["closest"]:
        lines += [f"- {item['term']} ({item['id']}, {item['path']}; likeness {item['score']}):", f"  {item['definition']}"]
    lines += ["", *["Note: " + note for note in found["notes"]]]
    return "\n".join(lines) + "\n"


def latest_tag(allowed_hosts: list, open_url=None, sleep=None) -> dict:
    """The newest fixed release in the releases feed: {'tag', 'updated', 'link'}.

    The tag is read from each entry's link (`/releases/tag/<tag>`) and id, never from
    its title, and "newest" means the highest version by `tag_order`, whatever order
    or timestamps the feed gives.
    """
    kwargs = {"open_url": open_url}
    if sleep is not None:
        kwargs["sleep"] = sleep
    reply = wf.http_get(FEED, allowed_hosts, **kwargs)
    newest = wc.newest_release(wf.parse_feed(reply["body"]), RELEASE_TAG, tag_order)
    if newest is None:
        raise RulesError("the releases feed lists no dated release")
    return newest


# --- diffing ------------------------------------------------------------------------


def _new_changelog(old: dict, new: dict) -> list:
    before = [json.dumps(entry, sort_keys=True) for entry in (old.get("updated") or [])]
    return [entry for entry in (new.get("updated") or [])
            if json.dumps(entry, sort_keys=True) not in before]


def category(section: str, change: dict) -> str:
    if change.get("order_only"):
        return "order"
    if change["field"] in POSITION[section]:
        return "moved"
    return CATEGORY.get(change["field"], "other")


def diff_releases(old_doc: dict, new_doc: dict) -> dict:
    """Compare two releases section by section, by identifier. Every field of every
    record is compared (see IGNORED for the few that are folded into another)."""
    old_flat, new_flat = flatten(old_doc), flatten(new_doc)
    sections = {}
    for name, fields in FIELDS.items():
        old, new = old_flat[name], new_flat[name]
        raw = wc.diff_whole(old, new, first=fields, ignore=IGNORED_IN[name])
        changed = []
        for entry in raw["changed"]:
            identifier = entry["id"]
            # position last: what changed in the record first, then where it went
            changes = ([c for c in entry["changes"] if c["field"] not in POSITION[name]]
                       + [c for c in entry["changes"] if c["field"] in POSITION[name]])
            kinds = sorted({category(name, change) for change in changes})
            row = {
                "id": identifier,
                "path": new[identifier]["path"],
                "name": new[identifier].get("name") or new[identifier].get("term"),
                "categories": kinds,
                "changes": changes,
                "new_changelog_entries": _new_changelog(old[identifier], new[identifier]),
            }
            if "moved" in kinds:
                row["old_path"] = old[identifier]["path"]
            changed.append(row)
        sections[name] = {
            "added": [{"id": i, "path": new[i]["path"], "name": new[i].get("name") or new[i].get("term"),
                       "text": text_of(new[i])} for i in raw["added"]],
            "removed": [{"id": i, "path": old[i]["path"], "name": old[i].get("name") or old[i].get("term"),
                         "text": text_of(old[i])} for i in raw["removed"]],
            "changed": changed,
            "unchanged": raw["unchanged"],
            "counts": {"old": len(old), "new": len(new)},
        }
    return sections


def is_empty(sections: dict) -> bool:
    return not any(body["added"] or body["removed"] or body["changed"] for body in sections.values())


def compare(old_tag: str, new_tag: str, releases: Path = RELEASES) -> dict:
    (old_doc, old_repeated), (new_doc, new_repeated) = read_release(old_tag, releases), read_release(new_tag, releases)
    manifests = {}
    for tag in (old_tag, new_tag):
        path = folder(tag, releases) / "manifest.json"
        manifests[tag] = wc.load_json(path) if path.is_file() else None
    old_schema = folder(old_tag, releases) / SCHEMA_FILE
    new_schema = folder(new_tag, releases) / SCHEMA_FILE
    schema_changed = None
    if old_schema.is_file() and new_schema.is_file():
        schema_changed = wc.sha256_file(old_schema) != wc.sha256_file(new_schema)
    errors = release_errors(old_tag, old_doc, old_repeated)
    if new_tag != old_tag:
        errors += release_errors(new_tag, new_doc, new_repeated)
    return {
        "kind": "fedramp-rules-diff",
        "old": {"tag": old_tag, "label_in_file": release_label(old_doc),
                "last_updated": old_doc.get("info", {}).get("last_updated"),
                "sha256": wc.sha256_file(folder(old_tag, releases) / DATA_FILE),
                "schema_check": check_schema(old_tag, releases)},
        "new": {"tag": new_tag, "label_in_file": release_label(new_doc),
                "last_updated": new_doc.get("info", {}).get("last_updated"),
                "sha256": wc.sha256_file(folder(new_tag, releases) / DATA_FILE),
                "schema_check": check_schema(new_tag, releases)},
        "schema_changed": schema_changed,
        "manifests": manifests,
        "errors": errors,
        "fields_not_compared_by_name": IGNORED,
        "sections": diff_releases(old_doc, new_doc),
        "document_changes": document_changes(old_doc, new_doc),
    }


def is_different(result: dict) -> bool:
    return not is_empty(result["sections"]) or bool(result.get("document_changes"))


def schema_failed(result: dict) -> bool:
    return any(result[side]["schema_check"]["problems"] for side in ("old", "new"))


# --- report --------------------------------------------------------------------------


def _schema_line(check: dict) -> str:
    if not check["checked"]:
        return "not checked (" + check.get("note", "no schema") + ")"
    return describe(check["problems"], check["unchecked"])


def render(result: dict, limit: int = 300) -> str:
    old, new, sections = result["old"], result["new"], result["sections"]
    document = result.get("document_changes") or []
    lines = [f"# FedRAMP Consolidated Rules: {old['tag']} to {new['tag']}", ""]
    if result.get("errors"):
        lines += [f"**ERROR: {error}.**" for error in result["errors"]]
        lines += ["", "**Do not rely on this comparison, and do not pin either release, until the "
                  "error above is explained.**", ""]
    lines += [
        f"- Old release: `{old['tag']}` (file says {old['label_in_file']}, last updated {old['last_updated']}), {old['sha256']}",
        f"- New release: `{new['tag']}` (file says {new['label_in_file']}, last updated {new['last_updated']}), {new['sha256']}",
        f"- Schema check, old: {_schema_line(old['schema_check'])}",
        f"- Schema check, new: {_schema_line(new['schema_check'])}",
    ]
    if result["schema_changed"]:
        lines.append("- **The schema itself changed between these releases.** Some differences below "
                     "are restructuring (fields moved or renamed), not new obligations. Read the "
                     "changelog comment beside each one.")
    for tag in (old["tag"], new["tag"]):
        manifest = result["manifests"].get(tag)
        if manifest and manifest.get("bytes_changed_at_tag"):
            lines.append(f"- **Warning: the bytes served for tag `{tag}` changed after the first download.** "
                         "See manifest.json in the release folder.")
    lines += ["- Every field of every record is compared. A field this script has no heading for is "
              "listed under \"Other changed fields\". What lies outside the records is under "
              "\"Document-level changes\"."]
    lines += ["", "Cite a rule by identifier, JSON path and release tag. "
              "This file is a comparison aid, not a source.", "",
              "## Summary", "",
              "| Section | In old | In new | Added | Removed | Changed | Unchanged |",
              "| --- | --- | --- | --- | --- | --- | --- |"]
    for name, title in SECTION_TITLES.items():
        body = sections[name]
        lines.append(f"| {title} | {body['counts']['old']} | {body['counts']['new']} | {len(body['added'])} "
                     f"| {len(body['removed'])} | {len(body['changed'])} | {body['unchanged']} |")
    lines += ["", f"Document-level changes (outside the records): {len(document)}"]
    if is_empty(sections):
        lines += ["", "No differences by identifier."]

    for name, title in SECTION_TITLES.items():
        body = sections[name]
        if not (body["added"] or body["removed"] or body["changed"]):
            continue
        lines += ["", f"## {title}"]
        for key, heading in (("added", "Added"), ("removed", "Removed")):
            if body[key]:
                lines += ["", f"### {heading} ({len(body[key])})", "", "| Identifier | Name | Text |", "| --- | --- | --- |"]
                lines += [f"| `{row['id']}` | {wc.show(row['name'], 80)} | {wc.show(row['text'], limit)} |"
                          for row in body[key]]
        for kind, heading in CATEGORY_TITLES.items():
            if kind == "changelog":
                rows = [row for row in body["changed"] if row["categories"] == ["changelog"]]
            else:
                rows = [row for row in body["changed"] if kind in row["categories"]]
            if not rows:
                continue
            lines += ["", f"### {heading} ({len(rows)})"]
            if kind == "changelog":
                lines += ["", "| Identifier | New changelog entry |", "| --- | --- |"]
                for row in rows:
                    notes = "; ".join(f"{e.get('date')}: {e.get('comment')}" for e in row["new_changelog_entries"])
                    lines.append(f"| `{row['id']}` | {wc.show(notes or '(entries removed or reworded)', limit)} |")
                continue
            lines += ["", "| Identifier | Field | Old | New | FedRAMP's changelog note |", "| --- | --- | --- | --- | --- |"]
            for row in rows:
                notes = "; ".join(f"{e.get('date')}: {e.get('comment')}" for e in row["new_changelog_entries"])
                for change in row["changes"]:
                    if category(name, change) != kind:
                        continue
                    before, after = wc.show_pair(change["old"], change["new"], limit)
                    lines.append(f"| `{row['id']}` | {change['field']} | {before} "
                                 f"| {after} | {wc.show(notes or '(none)', 200)} |")
    if document:
        lines += ["", f"## Document-level changes ({len(document)})", "",
                  "Differences outside the records: the file's own `info`, each process's and theme's "
                  "own fields, and whole containers of records that were added or removed.", "",
                  "| JSON path | Change | Old | New |", "| --- | --- | --- | --- |"]
        for row in document:
            before, after = wc.show_pair(row["old"], row["new"], limit)
            lines.append(f"| `{row['path']}` | {row['change']} | {before} | {after} |")
    return "\n".join(lines) + "\n"


def write(result: dict, diffs: Path = DIFFS) -> tuple:
    diffs = Path(diffs)
    diffs.mkdir(parents=True, exist_ok=True)
    stem = f"{result['old']['tag']}__{result['new']['tag']}"
    md, js = diffs / (stem + ".md"), diffs / (stem + ".json")
    md.write_text(render(result), encoding="utf-8")
    js.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return md, js


def pin_problems(tag: str, releases: Path = RELEASES, diffs: Path | None = None,
                 accept_unchecked_schema: bool = False) -> tuple:
    """(problems, checks): every reason `tag` may not be pinned, each as a plain
    sentence, and a record of what was checked. Nothing is written."""
    base = folder(tag, releases)
    diffs = Path(releases).parent / DIFFS.name if diffs is None else Path(diffs)
    doc, repeated = read_release(tag, releases)          # raises when missing or not JSON
    problems = release_errors(tag, doc, repeated)

    check = check_schema(tag, releases)
    if check["problems"]:
        problems.append(f"release {tag} fails its own schema ({len(check['problems'])} problem(s); "
                        f"the first is: {check['problems'][0]})")
    elif not check["checked"] and not accept_unchecked_schema:
        problems.append(f"release {tag} was not checked against its schema ({check.get('note', 'no schema')}); "
                        f"run `rules_diff fetch {tag}`, or pin with --accept-unchecked-schema if the user accepts that")

    sha = {name: wc.sha256_file(base / name) for name in SOURCES if (base / name).is_file()}
    manifest_path = base / "manifest.json"
    if not manifest_path.is_file():
        problems.append(f"release {tag} has no manifest.json, so there is no record of where its files "
                        f"came from; run `rules_diff fetch {tag}`")
    else:
        try:
            manifest = wc.load_json(manifest_path)
            recorded = {name: entry["sha256"] for name, entry in manifest["files"].items()}
            changed = manifest.get("bytes_changed_at_tag") or []
            if manifest.get("tag") != tag:
                problems.append(f"manifest.json in the folder for {tag} is for release {manifest.get('tag')}")
        except (ValueError, KeyError, TypeError, AttributeError):
            recorded, changed = None, []
            problems.append(f"manifest.json for {tag} cannot be read; run `rules_diff fetch {tag}` again")
        if recorded is not None:
            if DATA_FILE not in recorded:
                problems.append(f"manifest.json for {tag} has no entry for {DATA_FILE}")
            for name in sorted(sha):
                if name in recorded and recorded[name] != sha[name]:
                    problems.append(f"{name} on disk ({sha[name]}) is not the file that was downloaded "
                                    f"({recorded[name]}): it was changed after the download")
        if changed:
            names = ", ".join(sorted(str(entry.get("file")) for entry in changed))
            problems.append(f"the bytes served for tag {tag} changed after the first download ({names}); "
                            "read manifest.json, and the .refetched file if the tag still serves the other "
                            "bytes, before anything is pinned")

    reviewed = []
    for path in sorted(diffs.glob("*.json")) if diffs.is_dir() else []:
        sides = path.stem.split("__")
        if len(sides) != 2 or tag not in sides:
            continue
        try:
            report = wc.load_json(path)
            was = {side: report[side]["sha256"] for side in ("old", "new") if report[side]["tag"] == tag}
        except (ValueError, KeyError, TypeError):
            problems.append(f"the diff {path.name} cannot be read, so it cannot be matched to the file on disk")
            continue
        for side, recorded_sha in was.items():
            if recorded_sha != sha.get(DATA_FILE):
                problems.append(f"the diff {path.name} was made from other bytes ({recorded_sha}) than the "
                                f"file now on disk ({sha.get(DATA_FILE)}); run the diff again and review it")
        reviewed.append(path.name)
    checks = {
        "schema": {"checked": check["checked"], "problems": len(check["problems"]),
                   "keywords_not_enforced": check["unchecked"]},
        "bytes_match_manifest": not problems and manifest_path.is_file(),
        "diffs_matched": reviewed,
    }
    return problems, checks


def pin_release(tag: str, approved_by: str, releases: Path = RELEASES, pins: Path = wc.PINS,
                diffs: Path | None = None, accept_unchecked_schema: bool = False) -> dict:
    """Record `tag` as the release the fact checker cites. The user's decision, never automatic.

    Refused, with every reason named, unless: the file is JSON with no repeated key or
    identifier; it was checked against its schema and passed; manifest.json exists and
    the bytes on disk are the bytes it recorded; the tag never served other bytes; and
    every diff of this release on disk (in `diffs`, by default the diff folder beside
    `releases`) was made from these same bytes. `accept_unchecked_schema` allows a
    release that has no schema file, and is recorded in the pin.
    """
    wc.check_approver(approved_by)
    problems, checks = pin_problems(tag, releases, diffs, accept_unchecked_schema)
    if problems:
        raise RulesError(f"{tag} was not pinned. " + " ".join(f"({n}) {problem}." for n, problem in enumerate(problems, 1)))
    base = folder(tag, releases)
    files = {name: wc.sha256_file(base / name) for name in SOURCES if (base / name).is_file()}
    overrides = []
    if accept_unchecked_schema and not checks["schema"]["checked"]:
        overrides.append("accept-unchecked-schema: pinned without a schema check")
    return wc.set_pin(PIN_KIND, tag, files, approved_by, pins, overrides=overrides, checks=checks)


def show(identifier: str, allowed_hosts: list, releases: Path = RELEASES, pins: Path = wc.PINS,
         open_url=None, sleep=None, now: datetime.datetime | None = None) -> dict:
    """One record from the PINNED release, for the fact checker to cite.

    The pinned file is downloaded again in this call and its hash compared with the
    pin, so the citation rests on a fetch made in this run. `usable` is false, with the
    reason, when there is no pin, the fetch fails, or the bytes no longer match.
    """
    pin = wc.pinned(PIN_KIND, pins)
    if pin is None:
        return {"usable": False, "reason": "no FedRAMP rules release is pinned; check the live fedramp.gov page instead"}
    tag = pin.get("release") if isinstance(pin, dict) else None
    if not isinstance(tag, str) or not RELEASE_TAG.match(tag) or not isinstance(pin.get("files"), dict):
        # The name goes into a URL. Anything that is not a release tag stops here.
        return {"usable": False, "reason": f"the pinned release {tag!r} is not a release tag, or the pin "
                "has no file hashes; watch/pins.json was not written by `rules_diff pin`. The user must pin again"}
    stamp = (now or datetime.datetime.now(datetime.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    url = f"{REPO_RAW}/{tag}/{DATA_FILE}"
    out = {"usable": False, "release": tag, "pinned_on": pin.get("pinned_on"), "url": url, "retrieved_at": stamp}
    kwargs = {"open_url": open_url}
    if sleep is not None:
        kwargs["sleep"] = sleep
    try:
        body = wf.http_get(url, allowed_hosts, **kwargs)["body"]
    except wf.WatchError as error:
        return {**out, "reason": f"the pinned release could not be fetched in this run: {error}"}
    if wc.sha256_bytes(body) != pin["files"].get(DATA_FILE):
        return {**out, "reason": f"the bytes served for {tag} no longer match the pin; the user must review before it is cited"}
    doc = json.loads(body.decode("utf-8"))
    for section, records in flatten(doc).items():
        if identifier in records:
            record = records[identifier]
            out.update({"usable": True, "id": identifier, "section": section, "path": record["path"],
                        "text": text_of(record), "record": record,
                        "source_version": f"{tag} (last updated {doc['info'].get('last_updated')})",
                        "cite_as": f"{identifier}, {record['path']}, release {tag}, checked {stamp[:10]}"})
            break
    else:
        return {**out, "reason": f"{identifier} is not in release {tag}"}
    try:
        newest = latest_tag(allowed_hosts, open_url=open_url, sleep=sleep)["tag"]
        out["newer_release"] = newest if newest != tag else None
    except (wf.WatchError, RulesError) as error:
        out["newer_release"] = None
        out["newer_release_unknown"] = str(error)
    if out["newer_release"]:
        out["note"] = f"newer release exists: {out['newer_release']}"
    return out


# --- command line -------------------------------------------------------------------


def _summary(result: dict) -> str:
    parts = []
    for name, title in SECTION_TITLES.items():
        body = result["sections"][name]
        parts.append(f"  {title}: +{len(body['added'])} -{len(body['removed'])} ~{len(body['changed'])}")
    parts.append(f"  Document-level changes: {len(result.get('document_changes') or [])}")
    return "\n".join(parts)


MAX_PRINTED = 20


def _print_schema(tag: str, check: dict) -> None:
    """The schema result for one release, with its problems, on standard output."""
    print(f"schema check, {tag}: {_schema_line(check)}")
    for problem in check["problems"][:MAX_PRINTED]:
        print(f"  {problem}")
    if len(check["problems"]) > MAX_PRINTED:
        print(f"  ... and {len(check['problems']) - MAX_PRINTED} more (see manifest.json)")


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fetch and diff FedRAMP Consolidated Rules releases.")
    parser.add_argument("--config", default=str(wf.CONFIG))
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("latest")
    p_fetch = sub.add_parser("fetch")
    p_fetch.add_argument("tag")
    p_fetch.add_argument("--refresh", action="store_true")
    p_diff = sub.add_parser("diff")
    p_diff.add_argument("old")
    p_diff.add_argument("new")
    p_run = sub.add_parser("run")
    p_run.add_argument("--old")
    p_run.add_argument("--new")
    p_show = sub.add_parser("show")
    p_show.add_argument("identifier")
    p_related = sub.add_parser("related", help="download the provider profiles and definitions for a release")
    p_related.add_argument("tag")
    p_related.add_argument("--refresh", action="store_true")
    p_lookup = sub.add_parser("lookup", help="one record, read from the right file, fetched now")
    p_lookup.add_argument("identifier")
    p_find = sub.add_parser("find", help="records whose words overlap a sentence (finding only)")
    p_find.add_argument("text")
    p_find.add_argument("--limit", type=int, default=5)
    for p_who in (p_lookup, p_find):
        p_who.add_argument("--type", choices=["20x", "rev5"], help="certification type, when known")
        p_who.add_argument("--class", dest="cls", choices=["a", "b", "c", "d"], help="certification class, when known")
    p_lookup.add_argument("--path", choices=["Program", "Agency"])
    p_lookup.add_argument("--party", help="who the claim is about, e.g. Providers, Agencies, Assessors")
    p_lookup.add_argument("--as-of", help="YYYY-MM-DD; effective dates are compared with this day")
    p_lookup.add_argument("--narrative-file", help="a saved narrative page (or passage) to compare the record with")
    p_lookup.add_argument("--narrative-url", help="the published URL of that narrative page")
    p_lookup.add_argument("--save", help="folder to save the record in, as fedramp-rules-<identifier>.json "
                          "(what was printed) and .txt (FedRAMP's words only, for quoting and the re-check)")
    p_term = sub.add_parser("term", help="is this term defined or used in the rules; closest defined terms")
    p_term.add_argument("phrase")
    p_term.add_argument("--limit", type=int, default=5)
    p_term.add_argument("--save", help="folder to save the result in, as fedramp-terms-<phrase>.json and .txt")
    p_pin = sub.add_parser("pin")
    p_pin.add_argument("tag")
    p_pin.add_argument("--approved-by", required=True,
                       help="the name of the person who approved this pin, recorded as typed")
    p_pin.add_argument("--accept-unchecked-schema", action="store_true",
                       help="pin a release that has no schema file to check it against; recorded in the pin")
    args = parser.parse_args(argv)

    try:
        hosts = wf.load_config(Path(args.config))["allowed_hosts"]
        if args.command == "latest":
            newest = latest_tag(hosts)
            pin = wc.pinned(PIN_KIND)
            print(f"newest release: {newest['tag']} ({newest['updated']})")
            print(f"pinned release: {pin['release'] if pin else 'none'}")
            return EXIT_DIFFERENT if (pin is None or pin["release"] != newest["tag"]) else EXIT_SAME
        if args.command == "show":
            found = show(args.identifier, hosts)
            print(json.dumps(found, indent=2))
            return EXIT_SAME if found["usable"] else EXIT_ERROR
        if args.command == "fetch":
            manifest = fetch(args.tag, hosts, refresh=args.refresh)
            print(f"{args.tag}: {manifest['files'][DATA_FILE]['sha256']}")
            _print_schema(args.tag, manifest["schema_check"])
            for change in manifest["bytes_changed_at_tag"]:
                print(f"WARNING: {change['file']} at this tag has served bytes that differ from the first download")
            return EXIT_ERROR if manifest["schema_check"]["problems"] else EXIT_SAME
        if args.command == "lookup":
            as_of = datetime.date.fromisoformat(args.as_of) if args.as_of else None
            found = lookup(args.identifier, hosts, args.type, args.cls, args.path, args.party, as_of)
            if found["usable"] and (args.narrative_file or args.narrative_url):
                if not (args.narrative_file and args.narrative_url):
                    raise RulesError("--narrative-file and --narrative-url go together")
                passage = Path(args.narrative_file).read_text(encoding="utf-8", errors="replace")
                found["narrative_json_difference"] = rr.narrative_difference(found, passage, args.narrative_url)
                found["narrative_compared"] = {"page_url": args.narrative_url, "checked": "force word and timeframe "
                                               "number only; compare audience, class, path and dates yourself"}
            text = json.dumps(found, indent=2, ensure_ascii=False)
            if args.save and found["usable"]:
                target = Path(args.save) / f"fedramp-rules-{args.identifier}.json"
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text + "\n", encoding="utf-8")
                target.with_suffix(".txt").write_text(record_text(found), encoding="utf-8")
            print(text)
            return EXIT_SAME if found["usable"] else EXIT_ERROR
        if args.command == "term":
            found = term(args.phrase, hosts, args.limit)
            text = json.dumps(found, indent=2, ensure_ascii=False)
            if args.save and found["usable"]:
                slug = re.sub(r"[^a-z0-9]+", "-", args.phrase.lower()).strip("-")[:60] or "term"
                target = Path(args.save) / f"fedramp-terms-{slug}.json"
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text + "\n", encoding="utf-8")
                target.with_suffix(".txt").write_text(term_text(found), encoding="utf-8")
            print(text)
            return EXIT_SAME if found["usable"] else EXIT_ERROR
        if args.command == "find":
            found = find(args.text, hosts, args.type, args.cls, args.limit)
            print(json.dumps(found, indent=2, ensure_ascii=False))
            return EXIT_SAME if found["usable"] else EXIT_ERROR
        if args.command == "related":
            related = fetch_related(args.tag, hosts, refresh=args.refresh)["related"]
            for rel, entry in related["files"].items():
                print(f"{rel}: {entry['release']} (last_updated {entry['last_updated']}) {entry['sha256']}")
            for change in related["bytes_changed"]:
                print(f"WARNING: {change['file']} now differs from the first download; "
                      "the new bytes were saved beside it as .refetched")
            check = related["crosscheck"]
            for name, row in check["profiles"].items():
                if not row.get("agrees"):
                    print(f"WARNING: {name}: this project's reading of the complete rules does not match "
                          f"FedRAMP's profile ({json.dumps(row)[:300]})")
            print("cross-check: every profile matches this project's reading of the complete rules"
                  if check["agrees"] else "cross-check: DIFFERENCES FOUND (see the manifest)")
            print(f"{len(related['files'])} files recorded for {args.tag}; the pin was not touched")
            return EXIT_SAME
        if args.command == "pin":
            from scripts import approver
            wc.check_approver(args.approved_by)
            approver.confirm_by_person("pin", args.tag)       # a person at a terminal, or nothing changes
            pin = pin_release(args.tag, args.approved_by, accept_unchecked_schema=args.accept_unchecked_schema)
            print(f"pinned FedRAMP rules release {pin['release']} (approved by {pin['approved_by']})")
            for override in pin["overrides"]:
                print(f"override recorded in the pin: {override}")
            return EXIT_SAME
        if args.command == "diff":
            old_tag, new_tag = args.old, args.new
        else:
            pin = wc.pinned(PIN_KIND)
            old_tag = args.old or (pin["release"] if pin else None)
            new_tag = args.new or latest_tag(hosts)["tag"]
            if old_tag is None:
                manifest = fetch(new_tag, hosts)
                _print_schema(new_tag, manifest["schema_check"])
                print(f"no release is pinned, so there is nothing to diff {new_tag} against.")
                print(f"{new_tag} is downloaded. Pinning it is the user's decision: "
                      f"rules_diff pin {new_tag} --approved-by <name>")
                return EXIT_ERROR if manifest["schema_check"]["problems"] else EXIT_SAME
            if old_tag == new_tag:
                print(f"the pinned release {old_tag} is the newest release")
                return EXIT_SAME
            fetch(old_tag, hosts)
            fetch(new_tag, hosts)
        result = compare(old_tag, new_tag)
        md, js = write(result)
        print(f"{old_tag} -> {new_tag}")
        for side in ("old", "new"):
            _print_schema(result[side]["tag"], result[side]["schema_check"])
            manifest = result["manifests"].get(result[side]["tag"])
            if manifest and manifest.get("bytes_changed_at_tag"):
                print(f"WARNING: the bytes served for {result[side]['tag']} changed after the first download")
        print(_summary(result))
        print(f"wrote {md}\nwrote {js}")
        if args.command == "run":
            print("The pin was not moved.")
        for error in result["errors"]:
            print(f"error: {error}", file=sys.stderr)
        if schema_failed(result):
            print("error: a release fails its own schema (see above); do not pin it", file=sys.stderr)
        if result["errors"] or schema_failed(result):
            return EXIT_ERROR
        return EXIT_DIFFERENT if is_different(result) else EXIT_SAME
    except (RulesError, wf.WatchError, OSError, ValueError, KeyError) as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_ERROR
    except (AttributeError, TypeError) as error:
        print(f"error: a file is not shaped as this script expects ({error.__class__.__name__}: {error})",
              file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
