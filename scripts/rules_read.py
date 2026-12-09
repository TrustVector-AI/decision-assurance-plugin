"""Read one record of a FedRAMP Consolidated Rules file the way FedRAMP's own agent
guide says to. Standard library only. No network: `scripts.rules_diff` downloads the
files and hands them to these functions.

What FedRAMP says (https://www.fedramp.gov/2026/sources/#agents, read on 2026-12-06;
see watch/FEDRAMP_AGENT_GUIDE_NOTES.md):

* which file: the provider profile for a provider with a known certification type and
  class; the definitions file from the same release for a defined term; the complete
  rules for an agency, another actor, or a question across profiles;
* the release is `info.meta.baseline` + ".v" + `info.version`, recorded with
  `info.last_updated`, and related downloads must have the same release;
* a citation names the release, the rule ID, the JSON path and the file;
* "Read the statement, force, audience, conditions, and supporting information
  together."

Applicability, class overrides and effective dates follow the rules repository's guide
(watch/RULES_REPO_NOTES.md): a rule belongs to a subset whose `applicability` lists
types, paths, classes and who is affected; `varies_by_class.<class>.applicable`
overrides subset membership (true includes, false excludes, omitted inherits); a class
entry replaces each whole field it contains; effective dates sit on the process, or on
its `20x` and `rev5` blocks.

Nothing here decides a verdict. It lays out what the record says, for whom, from when.
"""

from __future__ import annotations

import datetime
import re

SECTIONS = ("rules", "definitions", "indicators", "controls")
TYPES = {"20x": "20x", "rev5": "Rev5"}             # how a type is written in buckets -> in applicability lists
FORCE_WORDS = ("MUST NOT", "SHOULD NOT", "MUST", "SHOULD", "MAY")
_JQ_KEY = re.compile(r'\["([^"\]]+)"\]')


class ReadError(Exception):
    """A rules file could not be read the way the guide requires."""


# --- release identity ----------------------------------------------------------------


def release_of(doc) -> dict:
    """{'release', 'last_updated', 'profiles', 'generated'} from a file's own metadata.

    `release` is None when the file does not carry a baseline and a version: such a
    file cannot be matched to a release and must not be cited as one."""
    info = doc.get("info") if isinstance(doc, dict) else None
    info = info if isinstance(info, dict) else {}
    meta = info.get("meta") if isinstance(info.get("meta"), dict) else {}
    baseline, version = meta.get("baseline"), info.get("version")
    release = f"{baseline}.v{version}" if isinstance(baseline, str) and baseline and version not in (None, "") else None
    return {"release": release, "last_updated": info.get("last_updated"),
            "profiles": meta.get("profiles"), "generated": meta.get("generated")}


def same_release(files: dict) -> list:
    """Problems that stop a set of files being used together. `files` maps a name to
    the file's `release_of()`. Empty list: every file reports one release and one
    `last_updated`."""
    problems = []
    for name, found in files.items():
        if not found.get("release"):
            problems.append(f"{name} does not state a release (info.meta.baseline and info.version)")
    releases = sorted({found["release"] for found in files.values() if found.get("release")})
    if len(releases) > 1:
        detail = "; ".join(f"{name}: {found.get('release')}" for name, found in files.items())
        problems.append(f"the files report different releases ({detail})")
    dates = sorted({str(found.get("last_updated")) for found in files.values()})
    if len(releases) == 1 and len(dates) > 1:
        detail = "; ".join(f"{name}: {found.get('last_updated')}" for name, found in files.items())
        problems.append(f"the files report release {releases[0]} with different last_updated dates ({detail})")
    return problems


def profile_covers(found: dict, cert_type: str, cls: str) -> bool | None:
    """Whether a file's `info.meta.profiles` names this type and class. None when the
    file does not say which profiles it covers."""
    profiles = found.get("profiles")
    if not isinstance(profiles, dict):
        return None
    classes = profiles.get(cert_type.lower())
    return isinstance(classes, list) and cls.lower() in [str(item).lower() for item in classes]


# --- paths and citations --------------------------------------------------------------


def dotted_path(jq_path: str) -> str:
    """`.FRR.AFC.data.all.CSO["AFC-CSO-INB"]` -> `FRR.AFC.data.all.CSO.AFC-CSO-INB`."""
    return _JQ_KEY.sub(lambda match: "." + match.group(1), jq_path).lstrip(".")


def cite(release: str, last_updated, identifier: str, json_path: str, file_name: str, retrieved: str) -> str:
    """The citation line: release, rule ID, JSON path, file, and the day it was read."""
    return (f"{release} (last_updated {last_updated}), rule {identifier}, path {json_path}, "
            f"file {file_name}, retrieved {retrieved}")


# --- class overrides -------------------------------------------------------------------


def for_class(record: dict, cls: str | None) -> tuple:
    """(record as it reads for this class, [fields the class entry replaced]).

    A class entry replaces each whole field it contains; fields it leaves out keep the
    common value. `applicable` is not a field of the rule and is handled by applies()."""
    by_class = record.get("varies_by_class")
    entry = by_class.get(cls.lower()) if isinstance(by_class, dict) and cls else None
    if not isinstance(entry, dict):
        return dict(record), []
    merged, replaced = dict(record), []
    for field, value in entry.items():
        if field == "applicable":
            continue
        merged[field] = value
        replaced.append(field)
    return merged, sorted(replaced)


def classes_that_differ(record: dict) -> dict:
    """{class: [fields]} for every class entry on the record. A reader with no class in
    mind must be told the rule does not read the same for every class."""
    by_class = record.get("varies_by_class")
    if not isinstance(by_class, dict):
        return {}
    return {name: sorted(body) for name, body in sorted(by_class.items()) if isinstance(body, dict)}


# --- applicability ---------------------------------------------------------------------


def subset_of(doc: dict, record: dict) -> dict | None:
    """The subset entry a rule belongs to: declared by the type's own block when the
    rule sits in a `20x` or `rev5` bucket and that block declares it, else by the process."""
    if "process" not in record:
        return None
    info = (((doc.get("FRR") or {}).get(record["process"]) or {}).get("info")) or {}
    block = info.get(record.get("bucket"))
    for holder in (block if isinstance(block, dict) else {}, info):
        subsets = holder.get("subsets")
        if isinstance(subsets, dict) and isinstance(subsets.get(record.get("subset")), dict):
            return subsets[record["subset"]]
    return None


def _lower(values) -> list:
    return [str(value).lower() for value in values] if isinstance(values, list) else []


def applies(doc: dict, record: dict, cert_type: str | None = None, cls: str | None = None,
            path: str | None = None, party: str | None = None) -> dict:
    """Whether the rule applies to the party described.

    `applies` is True, False, or None when a condition the answer turns on was not
    given. `checked` lists each condition as (what, given, allowed, result); `open`
    lists the conditions nobody stated, with what the record allows."""
    subset = subset_of(doc, record) or {}
    allowed = subset.get("applicability") if isinstance(subset.get("applicability"), dict) else {}
    checked, unstated = [], []
    verdict = True

    def test(what: str, given: str | None, options: list) -> None:
        nonlocal verdict
        if given is None:
            if options:
                unstated.append({"condition": what, "record_allows": options})
            return
        ok = given.lower() in _lower(options) if options else None
        checked.append({"condition": what, "given": given, "record_allows": options, "met": ok})
        if ok is False:
            verdict = False

    bucket = record.get("bucket")
    if bucket in TYPES and cert_type is not None:
        ok = cert_type.lower() == bucket
        checked.append({"condition": "bucket", "given": cert_type, "record_allows": [TYPES[bucket]], "met": ok})
        if not ok:
            verdict = False
    test("certification type", TYPES.get((cert_type or "").lower(), cert_type) if cert_type else None,
         allowed.get("types") or [])
    test("path", path, allowed.get("paths") or [])
    # Who is affected: the rule's own `affects` is the narrower statement; the subset's
    # is the fallback.
    test("affected party", party, record.get("affects") or allowed.get("affects") or [])

    by_class = record.get("varies_by_class") if isinstance(record.get("varies_by_class"), dict) else {}
    if cls is None:
        if allowed.get("classes"):
            unstated.append({"condition": "class", "record_allows": allowed["classes"]})
        flags = {name: body["applicable"] for name, body in sorted(by_class.items())
                 if isinstance(body, dict) and "applicable" in body}
        if flags:
            unstated.append({"condition": "class override", "record_allows": flags})
    else:
        entry = by_class.get(cls.lower())
        flag = entry.get("applicable") if isinstance(entry, dict) else None
        member = cls.lower() in _lower(allowed.get("classes")) if allowed.get("classes") else None
        if isinstance(flag, bool):
            checked.append({"condition": "class", "given": cls, "record_allows": allowed.get("classes") or [],
                            "met": flag, "override": f"varies_by_class.{cls.lower()}.applicable is {str(flag).lower()}"
                            + ("" if member is None else f"; subset membership alone would say {str(member).lower()}")})
            if not flag:
                verdict = False
        else:
            checked.append({"condition": "class", "given": cls, "record_allows": allowed.get("classes") or [],
                            "met": member})
            if member is False:
                verdict = False

    said = []
    for label, options in (("types", allowed.get("types")), ("paths", allowed.get("paths")),
                           ("classes", allowed.get("classes")),
                           ("affects", record.get("affects") or allowed.get("affects"))):
        if options:
            said.append(f"{label} {', '.join(str(option) for option in options)}")
    flags = {name: body["applicable"] for name, body in sorted(by_class.items())
             if isinstance(body, dict) and "applicable" in body}
    if flags:
        said.append("class overrides " + ", ".join(
            f"{name.upper()} {'included' if flag else 'excluded'}" for name, flag in flags.items()))
    if bucket in TYPES:
        said.append(f"in the {TYPES[bucket]}-only part of the process")
    summary = "The record's subset applies to: " + "; ".join(said) + "." if said else \
        "The record states no applicability."
    if verdict and unstated:
        verdict = None
    if verdict and any(row["met"] is None for row in checked):
        verdict = None                       # the record lists no options for something that was asked
    return {"applies": verdict, "summary": summary, "checked": checked, "open": unstated,
            "subset": {"id": record.get("subset"), "name": subset.get("name"),
                       "description": subset.get("description")} if subset else None}


# --- effective dates -------------------------------------------------------------------


def effective(doc: dict, record: dict, cert_type: str | None = None,
              as_of: datetime.date | None = None) -> dict:
    """The process's effective block(s) for this rule, as written, plus which dates
    have passed on `as_of`.

    A process carries either one `info.effective` or one each under `info.20x` and
    `info.rev5`. With no type given, both are returned: the dates can differ."""
    if "process" not in record:
        return {"blocks": {}, "note": "this record is not a process rule; no effective block applies to it"}
    info = (((doc.get("FRR") or {}).get(record["process"]) or {}).get("info")) or {}
    blocks = {}
    wanted = [cert_type.lower()] if cert_type else list(TYPES)
    if record.get("bucket") in TYPES:
        wanted = [record["bucket"]]
    for name in wanted:
        block = info.get(name)
        if isinstance(block, dict) and isinstance(block.get("effective"), dict):
            blocks[name] = block["effective"]
    if not blocks and isinstance(info.get("effective"), dict):
        blocks["all"] = info["effective"]
    out = {"blocks": blocks, "process_status": info.get("status")}
    if as_of is not None:
        reached = {}
        for name, block in blocks.items():
            dates = block.get("date") if isinstance(block.get("date"), dict) else {}
            row = {}
            for key in ("obtain", "maintain", "optional_adoption"):
                row[key] = _passed(dates.get(key), as_of)
            grace = dates.get("grace") if isinstance(dates.get("grace"), dict) else {}
            row["grace.default"] = _passed(grace.get("default"), as_of)
            reached[name] = {key: value for key, value in row.items() if value is not None}
        out["as_of"] = as_of.isoformat()
        out["date_reached_on_as_of"] = reached
    if not blocks:
        out["note"] = "the process states no effective block for this type"
    return out


def _passed(value, as_of: datetime.date) -> bool | None:
    try:
        return datetime.date.fromisoformat(str(value)) <= as_of
    except ValueError:
        return None


# --- defined terms ---------------------------------------------------------------------


def _definition_index(definitions_doc: dict) -> list:
    """[(identifier, record, [names])] for every definition in a definitions file."""
    rows = []
    data = ((definitions_doc.get("FRD") or {}).get("data")) or {}
    for bucket, items in data.items():
        if not isinstance(items, dict):
            continue
        for identifier, record in items.items():
            if not isinstance(record, dict):
                continue
            names = [record.get("term")] + list(record.get("alts") or [])
            rows.append((identifier, {**record, "bucket": bucket},
                         [name for name in names if isinstance(name, str) and name.strip()]))
    return rows


def definitions_for(record: dict, definitions_doc: dict) -> dict:
    """Every defined term the rule uses, resolved from the definitions file.

    Two sources, both reported: the names in the record's own `terms` list, and any
    term or alternative form from the definitions file that occurs as a whole word or
    phrase in the rule's words. `not_found` lists names in `terms` that the
    definitions file does not define: say so, never supply a meaning."""
    index = _definition_index(definitions_doc)
    by_name = {}
    for identifier, body, names in index:
        for name in names:
            by_name.setdefault(name.lower(), (identifier, body))
    found, missing = {}, []

    def add(identifier: str, body: dict, how: str, matched: str) -> None:
        if identifier in found:
            return
        jq = f'.FRD.data.{body["bucket"]}["{identifier}"]'
        found[identifier] = {"id": identifier, "term": body.get("term"), "definition": body.get("definition"),
                             "path": dotted_path(jq), "jq_path": jq, "found_by": how, "matched": matched}

    for name in record.get("terms") or []:
        hit = by_name.get(str(name).lower())
        if hit:
            add(hit[0], hit[1], "listed in the record's terms", str(name))
        else:
            missing.append(str(name))
    words = " ".join(_words_of(record))
    for identifier, body, names in index:
        for name in sorted(names, key=len, reverse=True):
            if re.search(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])", words, re.IGNORECASE):
                add(identifier, body, "occurs in the rule's words", name)
                break
    return {"definitions": list(found.values()), "not_found": missing}


def _words_of(record: dict) -> list:
    parts = []
    for key in ("statement", "following_information", "note", "notes"):
        value = record.get(key)
        if isinstance(value, str):
            parts.append(value)
        elif isinstance(value, list):
            parts.extend(str(item) for item in value)
    return parts


# --- finding a rule from words -----------------------------------------------------------


_STOP = {"the", "a", "an", "of", "to", "and", "or", "for", "in", "on", "be", "is", "are", "by", "with",
         "that", "this", "as", "at", "it", "its", "their", "all", "any", "before", "after", "from"}


def _tokens(text: str) -> list:
    return [word for word in re.findall(r"[a-z0-9]+", text.lower()) if word not in _STOP]


def search(flat: dict, text: str, limit: int = 5) -> list:
    """Records whose words overlap most with `text`, best first. This finds where to
    look; it is not evidence. Each row: id, section, path, score (share of the query's
    words found), statement."""
    wanted = set(_tokens(text))
    if not wanted:
        return []
    rows = []
    for section in SECTIONS:
        for identifier, record in (flat.get(section) or {}).items():
            words = _words_of(record) + [str(record.get("name") or "")]
            for body in (record.get("varies_by_class") or {}).values():
                if isinstance(body, dict):
                    words.extend(_words_of(body))
            have = set(_tokens(" ".join(words)))
            score = len(wanted & have) / len(wanted)
            if score > 0:
                rows.append({"id": identifier, "section": section, "path": dotted_path(record["path"]),
                             "score": round(score, 3), "statement": record.get("statement")
                             or record.get("definition") or record.get("name")})
    rows.sort(key=lambda row: (-row["score"], row["id"]))
    return rows[:limit]


def term_lookup(phrase: str, definitions_doc: dict, flat: dict, limit: int = 5) -> dict:
    """Whether FedRAMP defines or uses a term, and the closest terms it does define.

    `defined`: the definition whose term or listed alternative is the phrase (letter
    case and plural "s" aside). `used_in`: records of the complete rules whose words
    contain the phrase as written. `closest`: defined terms ranked by shared words and
    by likeness of spelling. Finding only: quote a definition from the file."""
    import difflib

    wanted = " ".join(phrase.lower().split())
    singular = wanted[:-1] if wanted.endswith("s") else wanted
    words = set(_tokens(phrase))
    defined, scored = None, []
    for bucket, items in ((definitions_doc.get("FRD") or {}).get("data") or {}).items():
        for identifier, item in (items or {}).items():
            if not isinstance(item, dict) or not item.get("term"):
                continue
            names = [str(item["term"])] + [str(alt) for alt in item.get("alts") or []]
            lowered = [" ".join(name.lower().split()) for name in names]
            row = {"id": identifier, "term": item["term"], "path": f"FRD.data.{bucket}.{identifier}",
                   "definition": item.get("definition"), "alts": item.get("alts") or []}
            if defined is None and (wanted in lowered or singular in lowered
                                    or wanted in [name + "s" for name in lowered]):
                defined = row
            shared = max((len(words & set(_tokens(name))) / max(len(words | set(_tokens(name))), 1))
                         for name in names) if words else 0.0
            likeness = max(difflib.SequenceMatcher(None, wanted, name).ratio() for name in lowered)
            in_definition = len(words & set(_tokens(str(item.get("definition") or "")))) / max(len(words), 1)
            score = round(0.5 * shared + 0.3 * likeness + 0.2 * in_definition, 3)
            scored.append({**row, "score": score, "shared_words": sorted(
                words & set(_tokens(" ".join(names))))})
    scored.sort(key=lambda row: (-row["score"], row["id"]))
    used_in = []
    for section in SECTIONS:
        for identifier, record in (flat.get(section) or {}).items():
            text = " ".join(_words_of(record) + [str(record.get("name") or "")]).lower()
            if wanted and wanted in " ".join(text.split()):
                used_in.append({"id": identifier, "section": section, "path": dotted_path(record["path"]),
                                "statement": record.get("statement") or record.get("definition")
                                or record.get("name")})
    return {"phrase": phrase, "defined": defined, "used_in": used_in[:20],
            "used_in_count": len(used_in),
            "closest": [row for row in scored if defined is None or row["id"] != defined["id"]][:limit]}


def force_words(text: str) -> list:
    """The obligation words (MUST, SHOULD, MAY and their negatives) in a sentence, in
    order. Used to compare a claim's force with a record's."""
    found = []
    for match in re.finditer(r"\b(MUST NOT|SHOULD NOT|MUST|SHOULD|MAY)\b", text):
        found.append(match.group(1))
    return found


def narrative_difference(found: dict, passage: str, page_url: str) -> dict | None:
    """What a narrative passage says differently from the record, where that can be
    read mechanically: the obligation word, and the number in the rule's timeframe.

    None means this function saw no difference, not that there is none: compare who is
    affected, the class, the path and the dates yourself. When a difference is
    returned the verdict is set from the record and the difference is reported, as
    FedRAMP's guide says: "identify the page and the versioned rule and describe the
    difference"."""
    record = found.get("record") or {}
    differences = []
    force = found.get("force")
    on_page = list(dict.fromkeys(force_words(passage)))
    if force and on_page and force not in on_page:
        differences.append(f"the page says {' and '.join(on_page)} where the record's force is {force}")
    unit, number = record.get("timeframe_type"), record.get("timeframe_num")
    if isinstance(unit, str) and number is not None:
        stem = re.escape(unit.rstrip("s"))
        seen = re.findall(rf"(\d+)\s+(?:[a-z]+\s+)?{stem}s?\b", passage, re.IGNORECASE)
        if seen and str(number) not in seen:
            differences.append(f"the page gives {' and '.join(dict.fromkeys(seen))} {unit} where the "
                               f"record's timeframe is {number} {unit}")
    if not differences:
        return None
    return {"page_url": page_url, "rule_id": found["id"],
            "description": "; ".join(differences) + f". Record: {found['cite_as']}."}
