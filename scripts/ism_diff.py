"""Download ASD ISM OSCAL releases and diff them by control id. Standard library only.

    python3 -m scripts.ism_diff latest                      # newest release tag (from the mirror's feed)
    python3 -m scripts.ism_diff fetch v2026.09.4 [--mirror] # download + compare hashes
    python3 -m scripts.ism_diff diff OLD NEW                # write the .md and .json diff
    python3 -m scripts.ism_diff run [--old V] [--new V] [--mirror]
    python3 -m scripts.ism_diff pin VERSION --approved-by "<your name>" [--from-mirror]
    python3 -m scripts.ism_diff show ISM-0123               # one control from the pinned release, re-fetched now

NETWORK: HTTPS GET only, and only to hosts in watch/feeds.yaml `allowed_hosts`
(through scripts.watch_fetch.http_get). No POSTs, no credentials.

The authoritative source is cyber.gov.au. Files from there are saved in
watch/ism/<version>/. The GitHub repository is a mirror: with --mirror its copies are
saved in watch/ism/<version>/mirror/ and compared, file by file, with the
authoritative ones. A mirror copy is used for a diff only when no authoritative copy
is on disk, and the report then says so on its first line. The mirror is ASD's own
copy, used as a fallback when cyber.gov.au cannot be reached: The user may pin it
(`pin --from-mirror`), and `show` cites it only when cyber.gov.au cannot be read,
always marked as the mirror and always waiting on the user's confirmation.

If cyber.gov.au does not answer scripts on this machine, the user can download the
artifacts in a browser and place them in watch/ism/<version>/ by hand; `fetch
--mirror` then records them in manifest.json and compares them with the mirror. A
file that is not an OSCAL catalog (an error page saved by mistake, for example) is
never kept under an artifact's name: it is set aside as `<name>.rejected` and
reported as a failed fetch.

The pin (watch/pins.json, key `ism`) is the release the fact checker cites. `run`
never moves it. Only `pin`, with a named approver, does, and only when the catalog on
disk is the copy that manifest.json recorded: the cyber.gov.au copy, or with
--from-mirror ASD's GitHub mirror copy (see `pin_problems`). `pin` is run by that person
in their own terminal: it asks them to type `pin <VERSION>` to confirm and refuses to
run without a terminal (scripts.approver.confirm_by_person). Claude shows the command;
it never runs it.

Exit codes: 0 no differences (or nothing to do), 10 differences written, 1 error
(including a release that repeats a control id or a JSON key: the diff is still
written, with the error on its first lines).
"""

from __future__ import annotations

import argparse
import datetime
import json
import re
import sys
from pathlib import Path

if __package__ in (None, ""):  # allow `python3 scripts/ism_diff.py`
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts import watch_common as wc
from scripts import watch_fetch as wf

RELEASES = wc.WATCH / "ism"
DIFFS = wc.WATCH / "ism-diff"
PIN_KIND = "ism"

AUTHORITATIVE = "https://www.cyber.gov.au/ism/oscal/{version}/artifacts/{name}"
MIRROR = "https://raw.githubusercontent.com/AustralianCyberSecurityCentre/ism-oscal/{version}/{name}"
FEED = "https://github.com/AustralianCyberSecurityCentre/ism-oscal/releases.atom"
# ASCII digits only, and nothing after the version, not even a line break: a version
# goes into a URL and a folder name.
VERSION = re.compile(r"^v\d{4}\.\d{2}\.\d{1,2}\Z", re.ASCII)

CATALOG = "ISM_catalog.json"
# Baseline name as it appears in the published file names, and the applicability code
# the catalog uses for it. The codes are not spelled out in the publication; the
# pairing is checked against the data in every diff (see `consistency`).
BASELINES = {
    "NON_CLASSIFIED": ("applicability", "NC"),
    "OFFICIAL_SENSITIVE": ("applicability", "OS"),
    "PROTECTED": ("applicability", "P"),
    "SECRET": ("applicability", "S"),
    "TOP_SECRET": ("applicability", "TS"),
    "E8_ML1": ("essential_eight", "ML1"),
    "E8_ML2": ("essential_eight", "ML2"),
    "E8_ML3": ("essential_eight", "ML3"),
}
CLASSIFICATION_ORDER = ["NC", "OS", "P", "S", "TS"]
E8_ORDER = ["ML1", "ML2", "ML3"]
CODE_NAMES = {"NC": "non-classified", "OS": "OFFICIAL: Sensitive", "P": "PROTECTED",
              "S": "SECRET", "TS": "TOP SECRET"}
ISM_NS = "https://cyber.gov.au/ns/ism/oscal/3.0"
# A control is compared whole. The fields below are read out of it by name; `other` is
# everything else in the control (extra parts, nested parts, parameters, links, props
# this script has no name for), so nothing is left out except what NOT_COMPARED names.
FIELDS = ["statement", "revision", "updated", "applicability", "essential_eight", "baselines",
          "title", "class", "other", "guideline", "section", "topic", "deeper_groups", "parent"]
MOVED = {"guideline", "section", "topic", "deeper_groups", "parent"}
KNOWN_PROPS = ("revision", "updated", "applicability", "essential-eight-applicability")
NOT_COMPARED = {
    "sort-id": "a prop that only numbers a control's or group's position in the file; "
               "a real move shows as a change of guideline, section or topic",
}

EXIT_SAME, EXIT_DIFFERENT, EXIT_ERROR = 0, 10, 1


class IsmError(Exception):
    """A release could not be fetched, read or compared."""


def resolved_name(baseline: str) -> str:
    return f"ISM_{baseline}-baseline-resolved-profile_catalog.json"


def artifact_names() -> list:
    return [CATALOG] + [resolved_name(name) for name in BASELINES]


def normal_version(text: str) -> str:
    version = text.strip()
    if not version.startswith("v"):
        version = "v" + version
    if not VERSION.match(version):
        raise IsmError(f"'{text}' is not an ISM OSCAL release version (expected v2026.09.4)")
    return version


# --- reading a catalog ----------------------------------------------------------------


def looks_like_catalog(body: bytes) -> bool:
    """The bytes parse as JSON with a top-level 'catalog' object, as an OSCAL catalog does."""
    try:
        doc = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return False
    return isinstance(doc, dict) and isinstance(doc.get("catalog"), dict)


def _props(item: dict, name: str) -> list:
    return [prop.get("value") for prop in item.get("props", []) if prop.get("name") == name]


def _ordered(values: list, order: list) -> list:
    known = [value for value in order if value in values]
    return known + sorted(set(values) - set(order))


def version_order(version: str) -> tuple:
    """Sort key for release versions: v2026.09.4 is newer than v2026.06.18."""
    return tuple(int(part) for part in version[1:].split("."))


def _list(value) -> list:
    return value if isinstance(value, list) else []


def _props_left(item: dict) -> list:
    """The props of a control or group that are not read by name: `sort-id` is dropped,
    a named prop keeps everything but its value (its value is compared by name)."""
    left = []
    for prop in _list(item.get("props")):
        if isinstance(prop, dict):
            if prop.get("name") in NOT_COMPARED:
                continue
            if prop.get("name") in KNOWN_PROPS:
                prop = {key: value for key, value in prop.items() if key != "value"}
        if prop not in left:
            left.append(prop)
    return left


def _prose(parts) -> list:
    """Every `prose` under a list of parts, in document order."""
    found = []
    for part in _list(parts):
        if isinstance(part, dict):
            if isinstance(part.get("prose"), str):
                found.append(part["prose"])
            found += _prose(part.get("parts"))
    return found


def _without_prose(parts) -> list:
    out = []
    for part in _list(parts):
        if isinstance(part, dict):
            part = {key: value for key, value in part.items() if key != "prose"}
            if "parts" in part:
                part["parts"] = _without_prose(part["parts"])
        out.append(part)
    return out


def _other(item: dict):
    """What a control holds beyond the fields read by name, or None."""
    rest = {key: value for key, value in item.items()
            if key not in ("id", "class", "title", "props", "parts", "controls")}
    props = _props_left(item)
    if props:
        rest["props"] = props
    parts = []
    for part in _list(item.get("parts")):
        if isinstance(part, dict) and part.get("name") == "statement":
            part = {key: value for key, value in part.items() if key != "prose"}
        parts.append(part)
    if parts:
        rest["parts"] = parts
    return rest or None


def walk(doc: dict) -> dict:
    """One pass over an OSCAL catalog: {'controls', 'duplicates', 'groups', 'problems'}.

    `controls` is {control id: record}. Groups carry no id, so a control's place is
    recorded by the titles of the groups above it, and `groups` is keyed by that list
    of titles joined with " > ". A control id that appears twice is kept once (the last
    one) and named in `duplicates`.
    """
    controls, duplicates, groups, problems = {}, [], {}, []

    def control(item, titles: list, parent) -> None:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            problems.append("a control without an id under " + (" > ".join(str(t) for t in titles) or "the catalog"))
            return
        statements = [part.get("prose", "") for part in _list(item.get("parts"))
                      if isinstance(part, dict) and part.get("name") == "statement"]
        revision, updated = _props(item, "revision"), _props(item, "updated")
        if item["id"] in controls:
            duplicates.append(item["id"])
        controls[item["id"]] = {
            "id": item["id"],
            "class": item.get("class"),
            "title": item.get("title"),
            "statement": " ".join(statements),
            "revision": revision[0] if revision else None,
            "updated": updated[0] if updated else None,
            "applicability": _ordered(_props(item, "applicability"), CLASSIFICATION_ORDER),
            "essential_eight": _ordered(_props(item, "essential-eight-applicability"), E8_ORDER),
            "guideline": titles[0] if titles else None,
            "section": titles[1] if len(titles) > 1 else None,
            "topic": titles[2] if len(titles) > 2 else None,
            "deeper_groups": titles[3:] or None,
            "parent": parent,
            "other": _other(item),
        }
        for child in _list(item.get("controls")):
            control(child, titles, item["id"])

    def group(item, titles: list) -> None:
        if not isinstance(item, dict):
            problems.append("a group that is not a JSON object under " + (" > ".join(str(t) for t in titles) or "the catalog"))
            return
        titles = titles + [item.get("title")]
        key = " > ".join(str(title) for title in titles)
        rest = {k: v for k, v in item.items() if k not in ("title", "props", "parts", "groups", "controls")}
        if _props_left(item):
            rest["props"] = _props_left(item)
        if _without_prose(item.get("parts")):
            rest["parts"] = _without_prose(item.get("parts"))
        entry = groups.setdefault(key, {"titles": titles, "text": [], "other": []})
        entry["text"] += _prose(item.get("parts"))
        entry["other"].append(rest)
        for child in _list(item.get("controls")):
            control(child, titles, None)
        for child in _list(item.get("groups")):
            group(child, titles)

    catalog = doc.get("catalog") if isinstance(doc, dict) else None
    if not isinstance(catalog, dict):
        raise IsmError("not an OSCAL catalog: no top-level 'catalog' key")
    for item in _list(catalog.get("groups")):
        group(item, [])
    for item in _list(catalog.get("controls")):
        control(item, [], None)
    return {"controls": controls, "duplicates": sorted(set(duplicates)), "groups": groups, "problems": problems}


def flatten(doc: dict) -> dict:
    """{control id: record} for one OSCAL catalog."""
    return walk(doc)["controls"]


def catalog_outline(doc: dict) -> dict:
    """The catalog without its groups and controls: metadata, back-matter, and anything
    else at the top."""
    catalog = doc.get("catalog", {})
    return {key: value for key, value in catalog.items() if key not in ("groups", "controls")}


def catalog_version(doc: dict) -> str:
    metadata = doc.get("catalog", {}).get("metadata", {}) if isinstance(doc, dict) else {}
    return str(metadata.get("version", "?")) if isinstance(metadata, dict) else "?"


def display_id(identifier: str) -> str:
    """ism-0123 -> ISM-0123, the form the ISM itself uses."""
    return "ISM-" + identifier[4:].upper() if identifier.startswith("ism-") else identifier


# --- files on disk -------------------------------------------------------------------


def folder(version: str, releases: Path = RELEASES) -> Path:
    return Path(releases) / normal_version(version)


def find(version: str, name: str, releases: Path = RELEASES) -> tuple:
    """(path, source) for an artifact: the authoritative copy if present, else the
    mirror copy, else (None, None)."""
    base = folder(version, releases)
    if (base / name).is_file():
        return base / name, "cyber.gov.au"
    if (base / "mirror" / name).is_file():
        return base / "mirror" / name, "mirror"
    return None, None


def catalog_problem(path: Path):
    """None when the file is an OSCAL catalog; otherwise a sentence saying why not."""
    try:
        doc = wc.read_json_strict(path)[0]
    except ValueError as error:
        return f"not JSON ({str(error)[:80]})"
    if not isinstance(doc, dict) or not isinstance(doc.get("catalog"), dict):
        return "JSON, but not an OSCAL catalog (no top-level 'catalog' object)"
    return None


def read_catalog(path: Path, version: str) -> tuple:
    try:
        doc, repeated = wc.read_json_strict(path)
    except ValueError as error:
        raise IsmError(f"{path.name} for {version} is not valid JSON ({error}); it is not an ISM catalog") from None
    return doc, repeated


def load_release(version: str, releases: Path = RELEASES) -> dict:
    """{'version', 'source', 'controls', 'baselines_loaded', 'sha256', 'metadata_version',
    'groups', 'outline', 'errors'}."""
    version = normal_version(version)
    path, source = find(version, CATALOG, releases)
    if path is None:
        raise IsmError(f"ISM release {version} is not downloaded: run `ism_diff fetch {version}`")
    doc, repeated = read_catalog(path, version)
    walked = walk(doc)
    controls = walked["controls"]
    errors = [f"release {version}: the key `{entry['key']}` appears {entry['times']} times inside one JSON "
              "object; only the last one was read, so the others were not compared" for entry in repeated]
    errors += [f"release {version}: the control id `{identifier}` appears more than once; only the last "
               "one was compared" for identifier in walked["duplicates"]]
    errors += [f"release {version}: {problem}; it was not compared" for problem in walked["problems"]]
    loaded = {}
    for baseline in BASELINES:
        profile_path, profile_source = find(version, resolved_name(baseline), releases)
        if profile_path is None or profile_source != source:
            continue
        loaded[baseline] = set(flatten(read_catalog(profile_path, version)[0]))
    if loaded:
        for identifier, record in controls.items():
            record["baselines"] = [name for name in BASELINES if name in loaded and identifier in loaded[name]]
    return {"version": version, "source": source, "controls": controls,
            "baselines_loaded": sorted(loaded), "membership": loaded,
            "sha256": wc.sha256_file(path), "metadata_version": catalog_version(doc),
            "groups": walked["groups"], "outline": catalog_outline(doc), "errors": errors}


def consistency(release: dict) -> list:
    """Does each resolved profile catalog hold exactly the controls whose props name
    that baseline? One row per loaded baseline."""
    rows = []
    for baseline in release["baselines_loaded"]:
        field, code = BASELINES[baseline]
        by_prop = {i for i, record in release["controls"].items() if code in record[field]}
        in_profile = release["membership"][baseline]
        rows.append({"baseline": baseline, "code": code, "by_prop": len(by_prop),
                     "in_profile": len(in_profile), "agree": by_prop == in_profile,
                     "only_prop": sorted(by_prop - in_profile)[:20],
                     "only_profile": sorted(in_profile - by_prop)[:20]})
    return rows


# --- fetching -----------------------------------------------------------------------


def _set_aside(path: Path, name: str | None = None) -> Path:
    """Move a file that is not a catalog out of the artifact's name, keeping it as
    `<name>.rejected` (or `.rejected-2`, ... so that nothing set aside earlier is lost)."""
    name = name or path.name
    number, kept = 1, path.with_name(name + ".rejected")
    while kept.exists():
        number += 1
        kept = path.with_name(f"{name}.rejected-{number}")
    path.rename(kept)
    return kept


def _try(url: str, target: Path, allowed_hosts: list, open_url, sleep) -> dict:
    """Download one artifact. The bytes reach `target` only if they are an OSCAL catalog;
    anything else (an error page with status 200, a cut-off download) is set aside as
    `<name>.rejected` and reported as a failed fetch."""
    part = target.with_name(target.name + ".part")
    try:
        got = wc.download(url, part, allowed_hosts, open_url=open_url, sleep=sleep)
    except wf.HostNotAllowed:
        raise
    except wf.WatchError as error:
        return {"url": url, "error": str(error)}
    problem = catalog_problem(part)
    if problem:
        kept = _set_aside(part, target.name)
        return {"url": url, "error": f"{url}: the reply is {problem}; kept as {kept.name}, not as {target.name}"}
    part.replace(target)
    return {"url": url, "sha256": got["sha256"], "bytes": got["bytes"]}


def _on_disk(target: Path, previous: dict | None) -> dict | None:
    """The manifest entry for a file already in place, or None when there is none (or
    the file there is not a catalog, in which case it is set aside).

    A file whose bytes are those the last manifest recorded keeps that record, with
    its URL if it was downloaded. A file whose bytes are not what the last manifest
    recorded says so in `changed_since_last_manifest`."""
    if not target.is_file():
        return None
    problem = catalog_problem(target)
    if problem:
        _set_aside(target)
        return None
    sha = wc.sha256_file(target)
    if previous and previous.get("sha256") == sha:
        return previous
    entry = {"sha256": sha, "bytes": target.stat().st_size, "note": "already on disk"}
    if previous and previous.get("sha256"):
        entry["changed_since_last_manifest"] = previous["sha256"]
    return entry


def fetch(version: str, allowed_hosts: list, releases: Path = RELEASES, mirror: bool = False,
          names: list | None = None, open_url=None, sleep=None,
          now: datetime.datetime | None = None) -> dict:
    """Download a release's artifacts and write manifest.json.

    cyber.gov.au is tried for every artifact not already on disk. If it does not give a
    usable reply for the first one it is asked for, the rest are not attempted (each
    attempt waits out a timeout). With `mirror`, the mirror's copies are fetched too and
    each pair of hashes compared. Without it, what an earlier `fetch --mirror` recorded
    about the mirror is kept as it is. A mismatch once recorded stays until both copies
    are on record and agree. Only OSCAL catalogs are kept under an artifact's name.
    """
    version = normal_version(version)
    base = folder(version, releases)
    stamp = (now or datetime.datetime.now(datetime.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        before = wc.load_json(base / "manifest.json")["files"] if (base / "manifest.json").is_file() else {}
    except (ValueError, KeyError, TypeError):
        before = {}
    files, host_down, rejected, asked = {}, None, [], False
    for name in names or artifact_names():
        entry = {}
        target = base / name
        was = before.get(name) if isinstance(before.get(name), dict) else {}
        had_file = target.is_file()
        on_disk = _on_disk(target, was.get("authoritative"))
        if had_file and on_disk is None:
            rejected.append(name)
        if on_disk is not None:
            entry["authoritative"] = on_disk
        elif host_down:
            entry["authoritative"] = {"url": AUTHORITATIVE.format(version=version, name=name),
                                      "error": "not attempted: " + host_down}
        else:
            entry["authoritative"] = _try(AUTHORITATIVE.format(version=version, name=name), target,
                                          allowed_hosts, open_url, sleep)
            if "error" in entry["authoritative"] and not asked:
                host_down = "cyber.gov.au did not give a usable reply for the first file"
            asked = True
        if mirror:
            mirror_target = base / "mirror" / name
            had_mirror = mirror_target.is_file()
            mirror_on_disk = _on_disk(mirror_target, was.get("mirror"))
            if had_mirror and mirror_on_disk is None:
                rejected.append("mirror/" + name)
            entry["mirror"] = mirror_on_disk or _try(MIRROR.format(version=version, name=name), mirror_target,
                                                     allowed_hosts, open_url, sleep)
        elif isinstance(was.get("mirror"), dict):
            entry["mirror"] = was["mirror"]      # not looked at in this run: the record is kept, not dropped
        both = "sha256" in entry["authoritative"] and "sha256" in entry.get("mirror", {})
        entry["hashes_match"] = (entry["authoritative"]["sha256"] == entry["mirror"]["sha256"]) if both else None
        if entry["hashes_match"] is None and was.get("hashes_match") is False:
            entry["hashes_match"] = False        # nothing in this run shows that the two copies agree now
        files[name] = entry
    manifest = {
        "version": version,
        "checked_at": stamp,
        "files": files,
        "authoritative_files": sorted(n for n, e in files.items() if "sha256" in e["authoritative"]),
        "mirror_files": sorted(n for n, e in files.items() if "sha256" in e.get("mirror", {})),
        "mismatches": sorted(n for n, e in files.items() if e["hashes_match"] is False),
        "changed_on_disk": sorted([n for n, e in files.items() if "changed_since_last_manifest" in e["authoritative"]]
                                  + ["mirror/" + n for n, e in files.items()
                                     if "changed_since_last_manifest" in e.get("mirror", {})]),
        "rejected": sorted(rejected),
    }
    base.mkdir(parents=True, exist_ok=True)
    wf.write_whole(base / "manifest.json", json.dumps(manifest, indent=2) + "\n")
    return manifest


def latest_version(allowed_hosts: list, open_url=None, sleep=None) -> dict:
    """The newest release in the MIRROR's feed: {'version', 'updated', 'link'}. Detection
    only. The version is read from each entry's link and id, never its title, and
    "newest" means the highest version number, whatever order or dates the feed gives."""
    kwargs = {"open_url": open_url}
    if sleep is not None:
        kwargs["sleep"] = sleep
    reply = wf.http_get(FEED, allowed_hosts, **kwargs)
    newest = wc.newest_release(wf.parse_feed(reply["body"]), VERSION, version_order)
    if newest is None:
        raise IsmError("the mirror's releases feed lists no release")
    return {"version": newest["tag"], "updated": newest["updated"], "link": newest["link"],
            "ignored": newest["ignored"]}


# --- diffing ------------------------------------------------------------------------


def describe_applicability(codes: list) -> str:
    if not codes:
        return "none"
    if set(CLASSIFICATION_ORDER) <= set(codes):
        return "ALL (" + ", ".join(codes) + ")"
    if len(codes) == 1:
        return f"{CODE_NAMES.get(codes[0], codes[0])} only ({codes[0]})"
    return ", ".join(codes)


def irap_scope(old: dict | None, new: dict | None) -> list:
    """Classifications whose assessment scope this change touches: every classification
    the control applied to before or applies to now."""
    codes = set((old or {}).get("applicability", [])) | set((new or {}).get("applicability", []))
    return _ordered(list(codes), CLASSIFICATION_ORDER)


def diff_releases(old: dict, new: dict) -> dict:
    fields = list(FIELDS)
    compare_baselines = sorted(set(old["baselines_loaded"]) & set(new["baselines_loaded"]))
    if not compare_baselines or old["baselines_loaded"] != new["baselines_loaded"]:
        fields.remove("baselines")
    raw = wc.diff_records(old["controls"], new["controls"], fields)

    def row(identifier: str, record: dict, before: dict | None, after: dict | None) -> dict:
        return {"id": identifier, "ism_id": display_id(identifier), "class": record["class"],
                "guideline": record["guideline"], "section": record["section"], "topic": record["topic"],
                "statement": record["statement"], "revision": record["revision"],
                "updated": record["updated"], "applicability": record["applicability"],
                "essential_eight": record["essential_eight"],
                "irap_scope": irap_scope(before, after), "irap_scope_flag": bool(irap_scope(before, after))}

    changed = []
    for entry in raw["changed"]:
        identifier = entry["id"]
        before, after = old["controls"][identifier], new["controls"][identifier]
        # A list holding the same entries in another order is reported as "order", not
        # as a change of its field.
        names = [change["field"] for change in entry["changes"] if not change.get("order_only")]
        kinds = []
        if "statement" in names or "title" in names:
            kinds.append("statement")
        if "revision" in names or "updated" in names:
            kinds.append("revision")
        if {"applicability", "essential_eight", "baselines"} & set(names):
            kinds.append("applicability")
        if MOVED & set(names):
            kinds.append("moved")
        if {"class", "other"} & set(names):
            kinds.append("other")
        if any(change.get("order_only") for change in entry["changes"]):
            kinds.append("order")
        scope = irap_scope(before, after)
        changed.append({
            "id": identifier, "ism_id": display_id(identifier), "class": after["class"],
            "guideline": after["guideline"], "section": after["section"], "topic": after["topic"],
            "kinds": kinds, "changes": entry["changes"],
            "irap_scope": scope,
            # A control that only moved in the document, or whose lists were only put in
            # another order, changes nobody's obligations.
            "irap_scope_flag": bool(scope) and not set(kinds) <= {"moved", "order"},
        })
    return {
        "added": [row(i, new["controls"][i], None, new["controls"][i]) for i in raw["added"]],
        "removed": [row(i, old["controls"][i], old["controls"][i], None) for i in raw["removed"]],
        "changed": changed,
        "unchanged": raw["unchanged"],
        "counts": {"old": len(old["controls"]), "new": len(new["controls"])},
        "baselines_compared": compare_baselines if "baselines" in fields else [],
    }


def is_empty(diff: dict) -> bool:
    return not (diff["added"] or diff["removed"] or diff["changed"])


def diff_groups(old: dict, new: dict) -> dict:
    """Groups compared by the titles above them: which exist on one side only, and
    which kept their titles but changed their own text (or anything else they hold
    besides their controls)."""
    changed = []
    for key in sorted(set(old) & set(new)):
        for field in ("text", "other"):
            before, after = old[key][field], new[key][field]
            if field == "text":
                before, after = " ".join(before), " ".join(after)
            change = wc.difference(field, before, after)
            if change:
                changed.append({"group": key, "titles": new[key]["titles"], **change})
    return {"counts": {"old": len(old), "new": len(new)},
            "added": sorted(set(new) - set(old)), "removed": sorted(set(old) - set(new)),
            "changed": changed}


def compare(old_version: str, new_version: str, releases: Path = RELEASES) -> dict:
    old, new = load_release(old_version, releases), load_release(new_version, releases)
    manifests = {}
    for release in (old, new):
        path = folder(release["version"], releases) / "manifest.json"
        manifests[release["version"]] = wc.load_json(path) if path.is_file() else None

    def side(release: dict) -> dict:
        return {"version": release["version"], "metadata_version": release["metadata_version"],
                "source": release["source"], "sha256": release["sha256"],
                "baselines_loaded": release["baselines_loaded"], "consistency": consistency(release)}

    errors = old["errors"] + (new["errors"] if new["version"] != old["version"] else [])
    return {"kind": "ism-oscal-diff", "old": side(old), "new": side(new),
            "authoritative": old["source"] == "cyber.gov.au" and new["source"] == "cyber.gov.au",
            "manifests": manifests, "errors": errors, "not_compared": NOT_COMPARED,
            "diff": diff_releases(old, new),
            "groups": diff_groups(old["groups"], new["groups"]),
            "catalog_changes": wc.tree_changes(old["outline"], new["outline"], ".catalog")}


def is_different(result: dict) -> bool:
    groups = result.get("groups") or {"added": [], "removed": [], "changed": []}
    return (not is_empty(result["diff"]) or bool(groups["added"] or groups["removed"] or groups["changed"])
            or bool(result.get("catalog_changes")))


# --- report --------------------------------------------------------------------------


def _change_text(change: dict) -> tuple:
    if change["field"] == "applicability":
        return describe_applicability(change["old"] or []), describe_applicability(change["new"] or [])
    return wc.show_pair(change["old"], change["new"])


def _scope_label(row: dict) -> str:
    if row["irap_scope_flag"]:
        return ", ".join(row["irap_scope"])
    if set(row["kinds"]) <= {"moved"}:
        return "(position only)"
    if set(row["kinds"]) <= {"moved", "order"}:
        return "(order or position only)"
    return "(no classification is listed for this control)"


def render(result: dict) -> str:
    old, new, diff = result["old"], result["new"], result["diff"]
    groups = result.get("groups") or {"counts": {}, "added": [], "removed": [], "changed": []}
    catalog = result.get("catalog_changes") or []
    lines = [f"# ASD ISM OSCAL: {old['version']} to {new['version']}", ""]
    if result.get("errors"):
        lines += [f"**ERROR: {error}.**" for error in result["errors"]]
        lines += ["", "**Do not rely on this comparison, and do not pin either release, until the "
                  "error above is explained.**", ""]
    if not result["authoritative"]:
        lines += ["> **MIRROR COPY. Detection only.** At least one side of this comparison was read from "
                  "the GitHub mirror because no cyber.gov.au copy is on disk. Do not cite it and do not "
                  "pin from it. Get the artifacts from cyber.gov.au and re-run.", ""]
    for label, side in (("Old", old), ("New", new)):
        lines.append(f"- {label} release: `{side['version']}` (catalog metadata says {side['metadata_version']}), "
                     f"read from {side['source']}, {side['sha256']}")
    for version, manifest in result["manifests"].items():
        if manifest and manifest["mismatches"]:
            lines.append(f"- **Warning: mirror and cyber.gov.au copies differ for {version}:** "
                         + ", ".join(manifest["mismatches"]))
        elif manifest and manifest["authoritative_files"] and manifest["mirror_files"]:
            lines.append(f"- Mirror and cyber.gov.au copies of {version} have the same hashes.")
    for side in (old, new):
        bad = [row for row in side["consistency"] if not row["agree"]]
        if side["consistency"] and not bad:
            lines.append(f"- {side['version']}: every resolved profile catalog holds exactly the controls "
                         "whose applicability props name that baseline.")
        for row in bad:
            lines.append(f"- **{side['version']}: baseline {row['baseline']} disagrees with the `{row['code']}` "
                         f"props** ({row['in_profile']} controls in the profile, {row['by_prop']} by prop).")
    lines.append("- Each control is compared whole, except its `sort-id` prop (a position number). "
                 "Group text and the catalog's own metadata are compared in the last sections.")
    lines += ["", "An IRAP assessment is made against the ISM current at the time, so every change below "
              "can change what an assessor tests. The last column names the classifications affected.", "",
              "## Summary", "",
              f"- Controls in {old['version']}: {diff['counts']['old']}; in {new['version']}: {diff['counts']['new']}",
              f"- Added: {len(diff['added'])}; removed: {len(diff['removed'])}; changed: {len(diff['changed'])}; "
              f"unchanged: {diff['unchanged']}"]
    for kind, title in (("statement", "statement text"), ("applicability", "applicability"),
                        ("revision", "revision or updated props"), ("moved", "position in the document"),
                        ("other", "anything else in the control (class, other parts, parameters, links, other props)"),
                        ("order", "only the order of a list")):
        count = sum(1 for row in diff["changed"] if kind in row["kinds"])
        lines.append(f"- Changed {title}: {count}")
    lines.append(f"- Groups: {groups['counts'].get('old', 0)} in {old['version']}, {groups['counts'].get('new', 0)} "
                 f"in {new['version']}; text changed: {len(groups['changed'])}; added: {len(groups['added'])}; "
                 f"removed: {len(groups['removed'])}")
    lines.append(f"- Catalog-level changes (metadata, back matter): {len(catalog)}")
    if is_empty(diff):
        lines += ["", "No differences by control id."]

    guidelines = []
    for row in diff["added"] + diff["removed"] + diff["changed"]:
        if row["guideline"] not in guidelines:
            guidelines.append(row["guideline"])
    for guideline in guidelines:
        lines += ["", f"## {guideline or '(no guideline)'}"]
        for key, heading in (("added", "Added"), ("removed", "Removed")):
            rows = [row for row in diff[key] if row["guideline"] == guideline]
            if rows:
                lines += ["", f"### {heading} ({len(rows)})", "",
                          "| Control | Topic | Statement | Rev | Updated | Applicability | E8 | IRAP scope |",
                          "| --- | --- | --- | --- | --- | --- | --- | --- |"]
                lines += [f"| {row['ism_id']} | {wc.show(row['topic'], 60)} | {wc.show(row['statement'])} "
                          f"| {row['revision'] or ''} | {row['updated'] or ''} "
                          f"| {describe_applicability(row['applicability'])} "
                          f"| {', '.join(row['essential_eight'])} | {', '.join(row['irap_scope'])} |"
                          for row in rows]
        rows = [row for row in diff["changed"] if row["guideline"] == guideline]
        if rows:
            lines += ["", f"### Changed ({len(rows)})", "",
                      "| Control | Field | Old | New | IRAP scope |", "| --- | --- | --- | --- | --- |"]
            for row in rows:
                for change in row["changes"]:
                    before, after = _change_text(change)
                    field = change["field"] + (" (order only)" if change.get("order_only") else "")
                    lines.append(f"| {row['ism_id']} | {field} | {before} | {after} | {_scope_label(row)} |")
    if groups["changed"]:
        lines += ["", f"## Group text changed ({len(groups['changed'])})", "",
                  "Groups (guidelines, sections, topics) that kept their titles but whose own text changed. "
                  "This text frames the controls under it; it is not a control.", "",
                  "| Group | Field | Old | New |", "| --- | --- | --- | --- |"]
        for row in groups["changed"]:
            before, after = wc.show_pair(row["old"], row["new"])
            field = row["field"] + (" (order only)" if row.get("order_only") else "")
            lines.append(f"| {wc.show(row['group'], 200)} | {field} | {before} | {after} |")
    for key, heading in (("added", "Groups added"), ("removed", "Groups removed")):
        if groups[key]:
            lines += ["", f"## {heading} ({len(groups[key])})", "",
                      "A group that was given a new title appears once here as added and once as removed.", ""]
            lines += [f"- {wc.show(name, 300)}" for name in groups[key]]
    if catalog:
        lines += ["", f"## Catalog-level changes ({len(catalog)})", "",
                  "| JSON path | Change | Old | New |", "| --- | --- | --- | --- |"]
        for row in catalog:
            before, after = wc.show_pair(row["old"], row["new"])
            lines.append(f"| `{row['path']}` | {row['change']} | {before} | {after} |")
    return "\n".join(lines) + "\n"


def write(result: dict, diffs: Path = DIFFS) -> tuple:
    diffs = Path(diffs)
    diffs.mkdir(parents=True, exist_ok=True)
    stem = f"{result['old']['version']}__{result['new']['version']}"
    md, js = diffs / (stem + ".md"), diffs / (stem + ".json")
    md.write_text(render(result), encoding="utf-8")
    js.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return md, js


def pin_problems(version: str, releases: Path = RELEASES, diffs: Path | None = None,
                 from_mirror: bool = False) -> tuple:
    """(problems, checks): every reason `version` may not be pinned, each as a plain
    sentence, and a record of what was checked. Nothing is written.

    With `from_mirror`, the copy checked is ASD's GitHub mirror, for when cyber.gov.au
    cannot be reached. It is refused while a cyber.gov.au copy is on disk (pin that),
    and unless manifest.json records the address this script downloaded it from."""
    version = normal_version(version)
    base = folder(version, releases)
    diffs = Path(releases).parent / DIFFS.name if diffs is None else Path(diffs)
    copy = "mirror" if from_mirror else "authoritative"
    if from_mirror and (base / CATALOG).is_file():
        raise IsmError(f"a cyber.gov.au copy of {CATALOG} for {version} is on disk; pin it without --from-mirror")
    src = base / "mirror" if from_mirror else base
    if not (src / CATALOG).is_file():
        raise IsmError(f"no mirror copy of {CATALOG} for {version} is on disk; run `ism_diff fetch {version} --mirror`"
                       if from_mirror else
                       f"no cyber.gov.au copy of {CATALOG} for {version} is on disk. "
                       "To pin ASD's GitHub mirror copy instead, use --from-mirror.")
    problems = []
    sha = {name: wc.sha256_file(src / name) for name in artifact_names() if (src / name).is_file()}

    # 1. the catalog is an OSCAL catalog, for this version, with no repeated id or key
    try:
        doc, repeated = wc.read_json_strict(src / CATALOG)
        walked = walk(doc)
    except (ValueError, IsmError) as error:
        doc, repeated, walked = None, [], None
        problems.append(f"{CATALOG} for {version} is not an ISM catalog ({str(error)[:120]}): "
                        "it is not what cyber.gov.au publishes")
    if doc is not None:
        if "v" + catalog_version(doc) != version:
            problems.append(f"the catalog on disk says it is version {catalog_version(doc)}, not {version[1:]}")
        problems += [f"the key `{entry['key']}` appears {entry['times']} times inside one JSON object of {CATALOG}"
                     for entry in repeated]
        problems += [f"the control id `{identifier}` appears more than once in {CATALOG}"
                     for identifier in walked["duplicates"]]
        problems += [f"{CATALOG} holds {problem}" for problem in walked["problems"]]

    # 2. manifest.json records these bytes as the cyber.gov.au copy
    manifest_path = base / "manifest.json"
    source = None
    if not manifest_path.is_file():
        problems.append(f"there is no manifest.json for {version}, so there is no record of where the files "
                        f"came from; run `ism_diff fetch {version} --mirror`")
    else:
        try:
            manifest = wc.load_json(manifest_path)
            entries = {name: entry.get(copy, {}) for name, entry in manifest["files"].items()}
            mismatches = list(manifest["mismatches"])
            changed = list(manifest.get("changed_on_disk") or [])
            recorded_version = manifest.get("version")
        except (ValueError, KeyError, TypeError, AttributeError):
            entries = None
            problems.append(f"manifest.json for {version} cannot be read; run `ism_diff fetch {version} --mirror` again")
        if entries is not None:
            if recorded_version != version:
                problems.append(f"manifest.json in the folder for {version} is for release {recorded_version}")
            if "sha256" not in entries.get(CATALOG, {}):
                problems.append(f"manifest.json for {version} records no mirror copy of {CATALOG}; run "
                                f"`ism_diff fetch {version} --mirror`" if from_mirror else
                                f"manifest.json for {version} records no cyber.gov.au copy of {CATALOG}, only "
                                "the mirror's; the file on disk is not known to be the authoritative one")
            elif from_mirror:
                source = "ASD GitHub mirror (cyber.gov.au not reachable)"
                if "url" not in entries[CATALOG]:
                    problems.append(f"the mirror copy of {CATALOG} for {version} was not downloaded from the mirror by "
                                    "this script (manifest.json records it as already on disk, with no address); "
                                    f"delete the `mirror` folder for {version} and run `ism_diff fetch {version} --mirror`")
            else:
                source = ("placed by hand, recorded as already on disk" if "url" not in entries[CATALOG]
                          else "downloaded from cyber.gov.au by this script")
            for name in sorted(sha):
                recorded = entries.get(name, {}).get("sha256")
                if recorded and recorded != sha[name]:
                    problems.append(f"{name} on disk ({sha[name]}) is not the file manifest.json recorded "
                                    f"({recorded}): it was changed after it was recorded")
            if mismatches:
                problems.append(f"mirror and cyber.gov.au copies of {version} differ ({', '.join(mismatches)}); "
                                "resolve that before pinning")
            if changed:
                problems.append(f"files for {version} were replaced on disk after they were first recorded "
                                f"({', '.join(changed)}); delete the folder for {version} and fetch or place the files again")

    # 3. every diff of this release on disk was made from these bytes
    reviewed = []
    for path in sorted(diffs.glob("*.json")) if diffs.is_dir() else []:
        sides = path.stem.split("__")
        if len(sides) != 2 or version not in sides:
            continue
        try:
            report = wc.load_json(path)
            was = [report[side] for side in ("old", "new") if report[side]["version"] == version]
            was = [(side["sha256"], side["source"]) for side in was]
        except (ValueError, KeyError, TypeError):
            problems.append(f"the diff {path.name} cannot be read, so it cannot be matched to the file on disk")
            continue
        for recorded_sha, _ in was:
            if recorded_sha != sha.get(CATALOG):
                problems.append(f"the diff {path.name} was made from other bytes ({recorded_sha}) than the "
                                f"catalog now on disk ({sha.get(CATALOG)}); run the diff again and review it")
        reviewed.append(path.name)
    checks = {"catalog_parses": doc is not None,
              "metadata_version": catalog_version(doc) if doc is not None else None,
              "authoritative_copy": source, "bytes_match_manifest": source is not None and not problems,
              "diffs_matched": reviewed, "copy": "mirror" if from_mirror else "cyber.gov.au"}
    return problems, checks


def pin_release(version: str, approved_by: str, releases: Path = RELEASES, pins: Path = wc.PINS,
                diffs: Path | None = None, from_mirror: bool = False) -> dict:
    """Record `version` as the ISM release the fact checker cites. The user's decision, never
    automatic, and only from a cyber.gov.au copy.

    Refused, with every reason named, unless: the catalog on disk parses as an OSCAL
    catalog whose metadata.version is this version, with no repeated control id or
    key; manifest.json records a cyber.gov.au copy and the bytes on disk are the bytes
    it recorded; the mirror, where compared, agrees; and every diff of this release on
    disk was made from these same bytes. There is no override for any of these.
    """
    version = normal_version(version)
    wc.check_approver(approved_by)
    problems, checks = pin_problems(version, releases, diffs, from_mirror=from_mirror)
    if problems:
        raise IsmError(f"{version} was not pinned. "
                       + " ".join(f"({n}) {problem}." for n, problem in enumerate(problems, 1)))
    base = folder(version, releases) / ("mirror" if from_mirror else "")
    files = {name: wc.sha256_file(base / name) for name in artifact_names() if (base / name).is_file()}
    return wc.set_pin(PIN_KIND, version, files, approved_by, pins, checks=checks)


def show(identifier: str, allowed_hosts: list, releases: Path = RELEASES, pins: Path = wc.PINS,
         open_url=None, sleep=None, now: datetime.datetime | None = None) -> dict:
    """One control from the PINNED ISM release, for the fact checker to cite.

    The pinned catalog is downloaded again in this call and its hash compared with the
    pin, so the citation rests on a fetch made in this run. cyber.gov.au, the
    authoritative source, is tried first. Only when it cannot be read is ASD's GitHub
    mirror read instead, at the pinned release's tag: the result then names the mirror
    (`asd-ism-oscal-mirror`, T3), says cyber.gov.au was not reachable, and sets
    `check_status` to "needs user confirmation". cyber.gov.au bytes that differ from a
    cyber.gov.au pin are a change to review, never a reason to read the mirror.
    `usable` is false, with the reason, when there is no pin, neither copy can be
    read, or the bytes no longer match the pin.
    """
    control_id = identifier.strip().lower()
    pin = wc.pinned(PIN_KIND, pins)
    if pin is None:
        return {"usable": False, "reason": "no ISM release is pinned, so the claim is Unverifiable. Pinning a "
                "release (from cyber.gov.au, or from ASD's GitHub mirror with --from-mirror) is the user's decision"}
    version = pin.get("release") if isinstance(pin, dict) else None
    if not isinstance(version, str) or not VERSION.match(version) or not isinstance(pin.get("files"), dict):
        # The name goes into a URL. Anything that is not a release version stops here.
        return {"usable": False, "reason": f"the pinned release {version!r} is not an ISM release version, or "
                "the pin has no file hashes; watch/pins.json was not written by `ism_diff pin`. The user must "
                "pin again, and until then the claim is Unverifiable"}
    stamp = (now or datetime.datetime.now(datetime.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    url = AUTHORITATIVE.format(version=version, name=CATALOG)
    out = {"usable": False, "release": version, "pinned_on": pin.get("pinned_on"), "url": url, "retrieved_at": stamp}
    kwargs = {"open_url": open_url}
    if sleep is not None:
        kwargs["sleep"] = sleep
    pinned_copy = (pin.get("checks") or {}).get("copy", "cyber.gov.au")
    out.update({"source_id": "asd-ism-oscal", "tier": "T2", "fallback": False})
    body = None
    try:
        got = wf.http_get(url, allowed_hosts, **kwargs)["body"]
        if wc.sha256_bytes(got) == pin["files"].get(CATALOG):
            body = got
        elif not looks_like_catalog(got):
            # A block or error page served with status 200 is not a new catalog: the site
            # could not be read, so the pinned bytes are tried on the mirror.
            unreachable = (f"cyber.gov.au answered with something that is not an OSCAL catalog "
                           f"for {version} (a block or error page)")
        elif pinned_copy == "cyber.gov.au":
            return {**out, "reason": f"the bytes cyber.gov.au serves for {version} no longer match the pin; "
                    "The user must review before it is cited"}
        else:
            unreachable = (f"cyber.gov.au answered with bytes other than the pinned mirror copy of {version}; "
                           "The user should review the difference")
    except wf.WatchError as error:
        unreachable = f"cyber.gov.au could not be fetched in this run: {error}"
    if body is None:
        mirror_url = MIRROR.format(version=version, name=CATALOG)
        try:
            got = wf.http_get(mirror_url, allowed_hosts, **kwargs)["body"]
        except wf.WatchError as error:
            return {**out, "reason": f"{unreachable}; ASD's GitHub mirror could not be fetched either "
                    f"({error}), so the claim is Unverifiable"}
        if wc.sha256_bytes(got) != pin["files"].get(CATALOG):
            return {**out, "url": mirror_url, "reason": f"{unreachable}; the mirror's copy of {version} does not "
                    "match the pin, so the claim is Unverifiable until the user reviews it"}
        body = got
        out.update({"url": mirror_url, "source_id": "asd-ism-oscal-mirror", "tier": "T3", "fallback": True,
                    "check_status": "needs user confirmation",
                    "fallback_reason": f"{unreachable}. Read from ASD's GitHub mirror at tag {version}; "
                                       "the verdict waits on the user's confirmation."})
    controls = flatten(json.loads(body.decode("utf-8")))
    if control_id not in controls:
        return {**out, "reason": f"{display_id(control_id)} is not in ISM release {version}"}
    record = controls[control_id]
    out.update({"usable": True, "id": control_id, "ism_id": display_id(control_id), "record": record,
                "text": record["statement"], "source_version": f"ISM {version}",
                "applicability": describe_applicability(record["applicability"]),
                "cite_as": f"{display_id(control_id)}, ISM {version}"
                           + (" (ASD GitHub mirror; cyber.gov.au not reachable)" if out["fallback"] else "")
                           + f", applicability {describe_applicability(record['applicability'])}, checked {stamp[:10]}"})
    try:
        newest = latest_version(allowed_hosts, open_url=open_url, sleep=sleep)["version"]
        out["newer_release"] = newest if newest != version else None
    except (wf.WatchError, IsmError) as error:
        out["newer_release"] = None
        out["newer_release_unknown"] = str(error)
    if out["newer_release"]:
        out["note"] = f"newer release exists: {out['newer_release']}"
    return out


# --- command line -------------------------------------------------------------------


def _print_manifest(manifest: dict) -> None:
    version = manifest["version"]
    print(f"{version}: {len(manifest['authoritative_files'])} file(s) from cyber.gov.au, "
          f"{len(manifest['mirror_files'])} from the mirror")
    first = manifest["files"].get(CATALOG, {})
    if "error" in first.get("authoritative", {}):
        print(f"  cyber.gov.au: {first['authoritative']['error']}")
    for name in manifest["mismatches"]:
        print(f"  WARNING: hash mismatch between mirror and cyber.gov.au: {name}")
    for name, entry in manifest["files"].items():
        for copy in ("authoritative", "mirror"):
            if "kept as" in entry.get(copy, {}).get("error", ""):
                print(f"  FAILED: {entry[copy]['error']}")
    for name in manifest.get("rejected", []):
        print(f"  FAILED: {name} on disk was not an OSCAL catalog; it was set aside as {name}.rejected")
    for name in manifest.get("changed_on_disk", []):
        print(f"  WARNING: {name} on disk is not the file recorded before")


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fetch and diff ASD ISM OSCAL releases.")
    parser.add_argument("--config", default=str(wf.CONFIG))
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("latest")
    p_fetch = sub.add_parser("fetch")
    p_fetch.add_argument("version")
    p_fetch.add_argument("--mirror", action="store_true")
    p_diff = sub.add_parser("diff")
    p_diff.add_argument("old")
    p_diff.add_argument("new")
    p_run = sub.add_parser("run")
    p_run.add_argument("--old")
    p_run.add_argument("--new")
    p_run.add_argument("--mirror", action="store_true")
    p_show = sub.add_parser("show")
    p_show.add_argument("identifier")
    p_pin = sub.add_parser("pin")
    p_pin.add_argument("version")
    p_pin.add_argument("--approved-by", required=True)
    p_pin.add_argument("--from-mirror", action="store_true",
                       help="pin ASD's GitHub mirror copy, when cyber.gov.au cannot be reached")
    args = parser.parse_args(argv)

    try:
        hosts = wf.load_config(Path(args.config))["allowed_hosts"]
        if args.command == "latest":
            newest = latest_version(hosts)
            pin = wc.pinned(PIN_KIND)
            print(f"newest release on the mirror: {newest['version']} ({newest['updated']})")
            print(f"pinned release: {pin['release'] if pin else 'none'}")
            return EXIT_DIFFERENT if (pin is None or pin["release"] != newest["version"]) else EXIT_SAME
        if args.command == "show":
            found = show(args.identifier, hosts)
            print(json.dumps(found, indent=2))
            return EXIT_SAME if found["usable"] else EXIT_ERROR
        if args.command == "fetch":
            manifest = fetch(args.version, hosts, mirror=args.mirror)
            _print_manifest(manifest)
            bad = manifest["mismatches"] or manifest["rejected"] or any(
                "kept as" in entry.get(copy, {}).get("error", "")
                for entry in manifest["files"].values() for copy in ("authoritative", "mirror"))
            return EXIT_ERROR if bad else EXIT_SAME
        if args.command == "pin":
            from scripts import approver
            wc.check_approver(args.approved_by)
            approver.confirm_by_person("pin", args.version)   # a person at a terminal, or nothing changes
            pin = pin_release(args.version, args.approved_by, from_mirror=args.from_mirror)
            print(f"pinned ISM release {pin['release']} (approved by {pin['approved_by']})")
            return EXIT_SAME
        if args.command == "diff":
            old_version, new_version = normal_version(args.old), normal_version(args.new)
        else:
            pin = wc.pinned(PIN_KIND)
            old_version = normal_version(args.old) if args.old else (pin["release"] if pin else None)
            new_version = normal_version(args.new) if args.new else latest_version(hosts)["version"]
            _print_manifest(fetch(new_version, hosts, mirror=args.mirror))
            if old_version is None:
                print(f"no ISM release is pinned, so there is nothing to diff {new_version} against.")
                print("Pinning is the user's decision, and needs the cyber.gov.au copy: "
                      f"ism_diff pin {new_version} --approved-by <name>")
                return EXIT_SAME
            if old_version == new_version:
                print(f"the pinned release {old_version} is the newest release")
                return EXIT_SAME
            _print_manifest(fetch(old_version, hosts, mirror=args.mirror))
        result = compare(old_version, new_version)
        md, js = write(result)
        diff = result["diff"]
        print(f"{old_version} -> {new_version}: +{len(diff['added'])} -{len(diff['removed'])} ~{len(diff['changed'])}")
        groups = result["groups"]
        print(f"groups: text changed {len(groups['changed'])}, added {len(groups['added'])}, "
              f"removed {len(groups['removed'])}; catalog-level changes: {len(result['catalog_changes'])}")
        if not result["authoritative"]:
            print("MIRROR COPY used: detection only, not citable, not pinnable")
        print(f"wrote {md}\nwrote {js}")
        if args.command == "run":
            print("The pin was not moved.")
        for error in result["errors"]:
            print(f"error: {error}", file=sys.stderr)
        if result["errors"]:
            return EXIT_ERROR
        return EXIT_DIFFERENT if is_different(result) else EXIT_SAME
    except (IsmError, wf.WatchError, OSError, ValueError, KeyError) as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_ERROR
    except (AttributeError, TypeError) as error:
        print(f"error: a file is not shaped as this script expects ({error.__class__.__name__}: {error})",
              file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
