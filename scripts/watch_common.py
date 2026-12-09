"""Shared pieces for the release-diff scripts (rules_diff.py, ism_diff.py).
Standard library only.

NETWORK: downloads go through scripts.watch_fetch.http_get, so they are HTTPS GET
requests to hosts in watch/feeds.yaml `allowed_hosts` and nowhere else.

Pins: watch/pins.json records which FedRAMP rules release and which ISM release the
fact checker cites. Nothing here moves a pin on its own. `set_pin` is called only by
the `pin` command of a diff script (`rules_diff pin`, `ism_diff pin`), which is run
only when the user has approved it. The approver is a name typed on the command line: it is
recorded as typed and is not proof of who typed it.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import re
from pathlib import Path

from scripts import state, watch_fetch

ROOT = Path(__file__).resolve().parent.parent
# Pins are written to the state folder (scripts/state.py) and read from the plugin's
# copy until the state folder has one.
WATCH = state.path("watch")
PINS = WATCH / "pins.json"


# --- pins -----------------------------------------------------------------------------


def load_pins(path: Path = PINS) -> dict:
    path = Path(path)
    if not path.is_file() and path == PINS:
        path = state.shipped("watch", "pins.json")
    if not path.is_file():
        return {}
    pins = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(pins, dict):
        raise ValueError(f"{path} does not hold a JSON object of pins")
    return pins


def pinned(kind: str, path: Path = PINS) -> dict | None:
    """The pin for 'fedramp_rules' or 'ism', or None if nothing is pinned yet."""
    return load_pins(path).get(kind)


def check_approver(approved_by) -> str:
    """The approver exactly as typed, or ValueError when it is empty or names an assistant.
    A pin is a person's decision. The test is scripts.approver.not_a_person, the same one
    lessons and setup use."""
    from scripts.approver import not_a_person
    if not isinstance(approved_by, str) or not approved_by.strip():
        raise ValueError("a pin needs the name of the person who approved it")
    why = not_a_person(approved_by)
    if why:
        raise ValueError(f"a pin is approved by a person: {why}. Give the name of the person "
                         "who approved this pin.")
    return approved_by


def set_pin(kind: str, release: str, files: dict, approved_by: str, path: Path = PINS,
            today: datetime.date | None = None, overrides: list | None = None,
            checks: dict | None = None) -> dict:
    """Record a pin. `files` maps file name to its sha256. Requires a named approver.

    `approved_by` is stored exactly as typed. `overrides` names every check that was
    switched off by a flag for this pin, and `checks` what was verified. Earlier pins
    are kept, oldest first, under `history`; `previous_release` is the last pinned
    release that was a different one.
    """
    check_approver(approved_by)
    pins = load_pins(path)
    previous = pins.get(kind)
    history = []
    if previous:
        history = list(previous.get("history") or [])
        history.append({key: value for key, value in previous.items() if key != "history"})
    earlier = [entry.get("release") for entry in history if entry.get("release") != release]
    pins[kind] = {
        "release": release,
        "pinned_on": (today or datetime.date.today()).isoformat(),
        "approved_by": approved_by,
        "files": files,
        "previous_release": earlier[-1] if earlier else None,
        "overrides": list(overrides or []),
        "checks": dict(checks or {}),
        "history": history,
    }
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    watch_fetch.write_whole(path, json.dumps(pins, indent=2, sort_keys=True) + "\n")
    return pins[kind]


# --- files ----------------------------------------------------------------------------


def sha256_bytes(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(Path(path).read_bytes())


def download(url: str, target: Path, allowed_hosts: list, open_url=None, sleep=None) -> dict:
    """GET one file from an allowed host and save it. Returns {'url', 'path', 'sha256', 'bytes'}."""
    kwargs = {"open_url": open_url}
    if sleep is not None:
        kwargs["sleep"] = sleep
    reply = watch_fetch.http_get(url, allowed_hosts, **kwargs)
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(reply["body"])
    return {"url": url, "path": str(target), "sha256": sha256_bytes(reply["body"]),
            "bytes": len(reply["body"])}


def load_json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def parse_json_strict(data) -> tuple:
    """(value, repeated_keys) for JSON text or bytes.

    `json.loads` keeps the last of two equal keys in one object and says nothing, so a
    record that appears twice would be compared once. Here every repeated key is
    returned as {'key', 'times'}. NaN and Infinity, which are not JSON, are refused.
    """
    repeated = []

    def pairs(items):
        counts = {}
        for key, _ in items:
            counts[key] = counts.get(key, 0) + 1
        repeated.extend({"key": key, "times": times} for key, times in counts.items() if times > 1)
        return dict(items)

    def constant(name):
        raise ValueError(f"{name} is not valid JSON")

    if isinstance(data, (bytes, bytearray)):
        data = bytes(data).decode("utf-8")
    return json.loads(data, object_pairs_hook=pairs, parse_constant=constant), repeated


def read_json_strict(path: Path) -> tuple:
    return parse_json_strict(Path(path).read_bytes())


# --- newest release in a GitHub releases feed -------------------------------------------

_TAG_IN_LINK = re.compile(r"/releases/tag/([^/?#]+)\Z")


def feed_tags(item: dict, pattern) -> set:
    """The release tags a feed entry names in its link and in its id. The title is
    free text that the publisher can set to anything, so it is not read."""
    candidates = set()
    link = _TAG_IN_LINK.search(item.get("link") or "")
    if link:
        candidates.add(link.group(1))
    guid = item.get("guid") or ""
    if "/" in guid:
        candidates.add(guid.rsplit("/", 1)[1])
    return {tag for tag in candidates if pattern.match(tag)}


def newest_release(items: list, pattern, order) -> dict | None:
    """The entry with the highest version, by `order(tag)`: {'tag', 'updated', 'link',
    'ignored'}. An entry whose link and id name two different releases is ignored and
    counted. Feed order, titles and timestamps play no part."""
    best, ignored = None, 0
    for item in items:
        tags = feed_tags(item, pattern)
        if len(tags) > 1:
            ignored += 1
            continue
        for tag in tags:
            if best is None or order(tag) > order(best["tag"]):
                best = {"tag": tag, "updated": item.get("published", ""), "link": item.get("link", "")}
    if best is not None:
        best["ignored"] = ignored
    return best


# --- diff by identifier ---------------------------------------------------------------


def _normal(value):
    """Compare text without regard to runs of whitespace; everything else as is, except
    that true and false are kept apart from 1 and 0 (to Python, True == 1)."""
    if isinstance(value, bool):
        return ("boolean", "true" if value else "false")   # a tuple: equal to no JSON value
    if isinstance(value, str):
        return " ".join(value.split())
    if isinstance(value, list):
        return [_normal(item) for item in value]
    if isinstance(value, dict):
        return {key: _normal(item) for key, item in sorted(value.items())}
    return value


def _unordered(value):
    """`_normal`, with every list sorted: equal for two values that differ only in the
    order of their lists."""
    if isinstance(value, list):
        return sorted((_unordered(item) for item in value), key=lambda item: json.dumps(item, sort_keys=True))
    if isinstance(value, dict):
        return {key: _unordered(item) for key, item in sorted(value.items())}
    return _normal(value)


def difference(field: str, before, after) -> dict | None:
    """None when the two values are the same; otherwise {'field', 'old', 'new'}, with
    'order_only': True added when they hold the same entries in a different order."""
    if _normal(before) == _normal(after):
        return None
    change = {"field": field, "old": before, "new": after}
    if _unordered(before) == _unordered(after):
        change["order_only"] = True
    return change


def _diff(old: dict, new: dict, fields_of) -> dict:
    added = sorted(set(new) - set(old))
    removed = sorted(set(old) - set(new))
    changed = []
    unchanged = 0
    for identifier in sorted(set(old) & set(new)):
        changes = []
        for field in fields_of(old[identifier], new[identifier]):
            change = difference(field, old[identifier].get(field), new[identifier].get(field))
            if change:
                changes.append(change)
        if changes:
            changed.append({"id": identifier, "changes": changes})
        else:
            unchanged += 1
    return {"added": added, "removed": removed, "changed": changed, "unchanged": unchanged}


def diff_records(old: dict, new: dict, fields: list) -> dict:
    """Compare two {identifier: record} maps field by field.

    Returns {'added': [ids], 'removed': [ids], 'changed': [{'id', 'changes': [{'field',
    'old', 'new'}]}], 'unchanged': count}. Only the named fields are compared, in the
    order given. Identifiers are reported in sorted order. A change that is only a
    different order of the same list entries carries 'order_only': True.
    """
    return _diff(old, new, lambda before, after: fields)


def diff_whole(old: dict, new: dict, first: list = (), ignore=()) -> dict:
    """Like `diff_records`, but EVERY field found in either record is compared, except
    those named in `ignore`. Fields in `first` are reported first, in that order; the
    rest follow in alphabetical order."""
    ignore = set(ignore)

    def fields_of(before: dict, after: dict) -> list:
        present = (set(before) | set(after)) - ignore
        known = [field for field in first if field in present]
        return known + sorted(present - set(known))

    return _diff(old, new, fields_of)


def is_empty(diff: dict) -> bool:
    return not (diff["added"] or diff["removed"] or diff["changed"])


def tree_changes(old, new, path: str = "") -> list:
    """Differences between two JSON values, by path: [{'path', 'change', 'old', 'new'}].

    Objects are walked key by key; a key on one side only is reported once, as added or
    removed, with its whole value. Lists and plain values are compared whole. `change`
    is added, removed, changed, or order only (the same list entries in another order).
    """
    out = []
    if isinstance(old, dict) and isinstance(new, dict):
        for key in sorted(set(old) | set(new)):
            here = f"{path}.{key}"
            if key not in old:
                out.append({"path": here, "change": "added", "old": None, "new": new[key]})
            elif key not in new:
                out.append({"path": here, "change": "removed", "old": old[key], "new": None})
            else:
                out += tree_changes(old[key], new[key], here)
        return out
    change = difference(path, old, new)
    if change:
        out.append({"path": path, "change": "order only" if change.get("order_only") else "changed",
                    "old": old, "new": new})
    return out


def _one_line(value) -> str:
    if value is None:
        return "(none)"
    text = value if isinstance(value, str) else json.dumps(value, sort_keys=True)
    return " ".join(text.split())


def _cell(text: str) -> str:
    return text.replace("|", "\\|")


def show(value, limit: int = 300) -> str:
    """One-line rendering of a field value for a Markdown table cell."""
    text = _cell(_one_line(value))
    return text if len(text) <= limit else text[: limit - 1] + "…"


LEAD = 60     # characters shown before the first difference when a pair is windowed


def show_pair(old, new, limit: int = 300) -> tuple:
    """The Old and New cells of one change.

    Normally each is `show(value, limit)`. When both are long and their first `limit`
    characters are the same, the two cells would read as identical, so both are cut to
    a window that starts LEAD characters before the first difference, and say how much
    was skipped.
    """
    before, after = show(old, limit), show(new, limit)
    if before != after:
        return before, after
    one, two = _one_line(old), _one_line(new)
    if one == two:
        return before, after
    at = next((i for i, (a, b) in enumerate(zip(one, two)) if a != b), min(len(one), len(two)))
    start = max(0, at - LEAD)

    def window(text: str) -> str:
        piece = text[start:start + limit]
        return (f"[first {start} characters are the same] …" + _cell(piece)
                + ("…" if start + limit < len(text) else ""))

    return window(one), window(two)
