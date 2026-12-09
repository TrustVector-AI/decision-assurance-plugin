"""Map registry entries to what rests on them: deadlines, eval answer keys, and the
decision records, cost models and fact-check reports in a folder. No network access.

    uv run python -m scripts.watch_map --registry-ids fedramp-deadlines fedramp-notices --folder /path/to/decisions
    uv run python -m scripts.watch_map --registry-ids asd-ism --folder . --json
    uv run python -m scripts.watch_map --suggest watch/inbox/2026-12-05.json

`--registry-ids` answers "if this source changed, what do I need to look at again?".
It needs `--folder`: the folder that holds the decision records, cost models and
reports. There is no default, because a search of the wrong folder that finds nothing
reads as "nothing rests on this".

`--suggest` gives a first guess at registry ids for each inbox item, from its feed and
its wording. It is a guess: the regulatory-watch skill confirms each one against the
page it fetched. The file may hold one item, a list of items, or an object with an
`items` list.

Exit codes: 0 done; 1 a file that had to be read could not be (the eval cases file
names a key twice, the inbox file is not what `--suggest` expects, the folder does not
exist); 2 wrong command line.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from schemas import yamlsafe
from schemas.registry import SourceRegistry, load_registry
from schemas.report_checks import under
from scripts import watch_fetch as wf

ROOT = Path(__file__).resolve().parent.parent
CASES = ROOT / "evals" / "cases.yaml"
SKIP_DIRS = {".git", ".venv", "node_modules", "__pycache__", ".pytest_cache", "watch", "fixtures"}

# The dates on the deadlines page are taken from the Consolidated Rules. A new rules
# release can move one of them before anyone has read the page again, so a change to
# an entry on the right also lists the deadlines read from the entry on the left.
DEADLINES_ALSO_REST_ON = {"fedramp-deadlines": ["fedramp-cr26", "fedramp-rules-repo"]}

ISM_WORDS = r"\b(ism|information security manual|irap|essential eight|asd|acsc)\b"

# Wording that points at a registry entry. Checked against an item's title and summary,
# in lower case. Plurals and verb endings are spelled out: "\bdeadline\b" does not match
# "deadlines".
HINTS = [
    (r"\brev\s?5\b.*\b(closeouts?|close out|certifications?|applications?|packages?|submissions?|li-?saas|endgame)\b|"
     r"\b(closeouts?|li-?saas)\b", ["fedramp-deadlines"]),
    (r"\b(deadlines?|grace periods?|effective dates?|cut-?off( date)?s?|"
     r"no longer accept(s|ed|ing)?|stop(s|ped)? accepting)\b", ["fedramp-deadlines"]),
    (r"\b(rfcs?|ntc)([- ]?\d{4})?\b|\brequests? for comments?\b|\bpublic comments?\b|\boutcomes?\b",
     ["fedramp-notices"]),
    (r"\b(consolidated rules|cr26|machine-readable rules|class [a-g]\b|20x)\b", ["fedramp-cr26", "fedramp-rules-repo"]),
    (r"\bmarketplace\b", ["fedramp-marketplace"]),
    (r"\b(bod|binding operational directives?|emergency directives?)\b", ["cisa-bod"]),
    (r"\b(ism|information security manual)\b", ["asd-ism"]),
    (r"\birap\b", ["asd-irap"]),
    (r"\b800-53\b", ["nist-800-53"]),
]
FEED_EXTRA = {
    "fedramp-notices": ["fedramp-notices"],
    "fedramp-rules-releases": ["fedramp-cr26"],
    "fedramp-rules-tags": ["fedramp-cr26"],
    "asd-ism-oscal-releases": ["asd-ism-oscal", "asd-ism", "asd-irap"],
}
GH_FEED = "gh-issues:"


def norm(value) -> str:
    """A registry id as people type it: case and surrounding spaces do not matter."""
    return value.strip().lower() if isinstance(value, str) else ""


def known_ids(registry: SourceRegistry) -> dict:
    """Normalised id -> the id as the registry spells it."""
    return {norm(entry.id): entry.id for entry in registry.entries}


def suggest(item: dict, feed_registry: dict, registry: SourceRegistry) -> list:
    """Registry ids an inbox item probably touches, most specific first. A guess."""
    found = []

    def add(ids) -> None:
        for identifier in ids:
            if identifier and identifier not in found and registry.has(identifier):
                found.append(identifier)

    text = f"{item.get('title') or ''} {item.get('summary') or ''}".lower()
    for pattern, ids in HINTS:
        if re.search(pattern, text):
            add(ids)
    # "baseline" alone is a NIST SP 800-53 word, but the ISM has baselines too.
    if re.search(r"\bbaselines?\b", text) and not re.search(ISM_WORDS, text):
        add(["nist-800-53"])
    feed = item.get("feed") if isinstance(item.get("feed"), str) else ""
    add(FEED_EXTRA.get(feed, []))
    add([feed_registry.get(feed)])
    if feed.startswith(GH_FEED):        # issues of a repository: the entries that live in that repository
        repository = "https://github.com/" + feed[len(GH_FEED):]
        add([entry.id for entry in registry.entries
             if any(under(url, repository) for url in [entry.url, *entry.other_urls])])
    return found


def feed_registry_ids(config: dict) -> dict:
    return {feed["id"]: feed.get("registry_id") for feed in config.get("feeds", []) + config.get("pages_to_poll", [])}


def inbox_items(data) -> list:
    """The items in an inbox file: one item, a list of items, or {"items": [...]}.
    Anything else is a ValueError with a plain message."""
    if isinstance(data, dict) and "items" in data:
        items = data["items"]
        if not isinstance(items, list):
            raise ValueError("its `items` is not a list")
    elif isinstance(data, dict):
        if not {"title", "guid", "feed"} & set(data):
            raise ValueError("it holds one object that has no title, guid or feed, so it is not an inbox item")
        items = [data]
    elif isinstance(data, list):
        items = data
    else:
        raise ValueError(f"it holds a {type(data).__name__}, not an item, a list of items "
                         "or an object with an `items` list")
    for position, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"item {position} is a {type(item).__name__}, not an object")
    return items


def _files(folder: Path, patterns: tuple):
    found = set()
    for pattern in patterns:
        for path in folder.rglob(pattern):
            if path.is_file() and not SKIP_DIRS & set(path.relative_to(folder).parts[:-1]):
                found.add(path)
    return sorted(found)


def _leaves(value, path: str = ""):
    """(path, value) for everything that is not a list or a mapping. A list entry with
    an `id` is named by it: `uncertainties.U1.basis`, not `uncertainties[0].basis`."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield from _leaves(item, f"{path}.{key}" if path else str(key))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            label = item.get("id") if isinstance(item, dict) else None
            named = isinstance(label, (str, int)) and not isinstance(label, bool)
            yield from _leaves(item, f"{path}.{label}" if named and path else f"{path}[{index}]")
    else:
        yield path, value


def _mappings(value):
    if isinstance(value, dict):
        yield value
        for item in value.values():
            yield from _mappings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _mappings(item)


def _mention(ids: set):
    """A pattern that finds any of these ids written as a whole word in lower-case text."""
    if not ids:
        return None
    names = "|".join(re.escape(norm(i)) for i in sorted(ids, key=len, reverse=True))
    return re.compile(rf"(?<![a-z0-9_./-])({names})(?![a-z0-9_-]|\.[a-z0-9])")


def _why_not_read(error: Exception) -> str:
    if isinstance(error, yamlsafe.DuplicateKeyError):
        return f"a key is named twice ({error})"
    if isinstance(error, yamlsafe.YamlSyntaxError):
        return f"not YAML that can be parsed ({error})"
    if isinstance(error, UnicodeDecodeError):
        return "not UTF-8 text"
    if isinstance(error, ValueError):
        return f"not JSON that can be parsed ({error})"
    return f"could not be opened ({error.__class__.__name__}: {error})"


def eval_cases(ids: set, known: dict, cases_path: Path) -> list:
    """Eval cases that name one of these ids anywhere: in `registry_ids`, in
    `must_cite_registry_id`, in `expected.registry_id`, or in the words of the case."""
    try:
        data = yamlsafe.load(Path(cases_path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError(f"the eval cases file {cases_path} was not read: {_why_not_read(error)}") from None
    cases = data.get("cases") if isinstance(data, dict) else None
    if not isinstance(cases, list):
        raise ValueError(f"the eval cases file {cases_path} has no `cases` list")
    mention, found = _mention(ids), []
    for case in cases:
        if not isinstance(case, dict) or mention is None:
            continue
        hits: dict = {}
        for path, value in _leaves(case):
            if isinstance(value, str):
                for name in mention.findall(value.lower()):
                    hits.setdefault(known[name], set()).add(re.sub(r"\[\d+\]$", "", path))
        if hits:
            expected = case.get("expected")
            found.append({"case": case.get("id"), "kind": case.get("kind"),
                          "input": case.get("claim") or case.get("input"),
                          "expected": (expected.get("verdict") if isinstance(expected, dict) else None) or expected,
                          "registry_ids": sorted(hits),
                          "found_in": sorted(set().union(*hits.values()))})
    return found


def _by_url(url, ids: set, registry: SourceRegistry):
    """The id, among these, whose registered address this URL sits under (the longest wins)."""
    best = None
    if isinstance(url, str) and url.strip():
        for identifier in sorted(ids):
            entry = registry.entry(identifier)
            for base in [entry.url, *entry.other_urls]:
                if under(url.strip(), base) and (best is None or len(base) > len(best[1])):
                    best = (identifier, base)
    return best[0] if best else None


def impact(registry_ids: list, registry: SourceRegistry, cases_path: Path = CASES,
           folder: Path | None = None) -> dict:
    """What rests on these registry entries. Raises ValueError when the eval cases file
    cannot be read; a file in `folder` that cannot be read is listed under `not_read`."""
    known = known_ids(registry)
    ids = {known[norm(i)] for i in registry_ids if norm(i) in known}
    unknown = sorted({str(i).strip() for i in registry_ids if norm(i) not in known})

    deadlines = []
    for deadline in registry.deadlines:
        row = {"id": deadline.id, "date": deadline.date.isoformat(), "description": deadline.description,
               "source": deadline.source}
        behind = sorted(ids & set(DEADLINES_ALSO_REST_ON.get(deadline.source, [])))
        if deadline.source in ids:
            deadlines.append(row)
        elif behind:
            deadlines.append({**row, "listed_because_of": behind})

    cases = eval_cases(ids, known, cases_path) if Path(cases_path).is_file() else []
    not_read = [] if Path(cases_path).is_file() else [
        {"path": str(cases_path), "reason": "the eval cases file does not exist"}]

    records, citing, cost_lines, verdicts = [], [], [], []
    if folder is not None:
        folder = Path(folder)
        cited: dict = {}             # path of a decision record -> why it is listed
        cost_refs: dict = {}         # path of a decision record -> the cost model paths its options name

        def relative(path: Path) -> str:
            return str(path.relative_to(folder))

        for path in _files(folder, ("*.yaml", "*.yml")):
            try:
                data = yamlsafe.load(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as error:
                not_read.append({"path": relative(path), "reason": _why_not_read(error)})
                continue
            if not isinstance(data, dict):
                continue
            if "decision_id" in data and "options" in data:
                records.append({"decision_id": data["decision_id"], "path": relative(path)})
                for where, value in _leaves(data):
                    name = norm(value)
                    if name.startswith("source:") and known.get(norm(name[len("source:"):])) in ids:
                        identifier = known[norm(name[len("source:"):])]
                        cited.setdefault(relative(path), []).append((identifier, f"{where}: source:{identifier}"))
                options = data["options"] if isinstance(data["options"], list) else []
                cost_refs[relative(path)] = [
                    (path.parent / option["cost_ref"]).resolve() for option in options
                    if isinstance(option, dict) and isinstance(option.get("cost_ref"), str)]
            for mapping in _mappings(data):
                identifier = known.get(norm(mapping.get("anchor")))
                if identifier in ids:
                    cost_lines.append({"path": relative(path), "line": mapping.get("id"), "anchor": identifier})

        for path in _files(folder, ("factcheck*.json",)):
            try:
                report = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as error:
                not_read.append({"path": relative(path), "reason": _why_not_read(error)})
                continue
            listed = report.get("verdicts") if isinstance(report, dict) else None
            for verdict in listed if isinstance(listed, list) else []:
                if not isinstance(verdict, dict):
                    continue
                identifier, how = known.get(norm(verdict.get("source_id"))), "source_id"
                if identifier not in ids:
                    identifier, how = None, "url"
                    if not norm(verdict.get("source_id")):      # no source named: go by the address it quotes
                        identifier = _by_url(verdict.get("url"), ids, registry)
                if identifier:
                    verdicts.append({"decision_id": report.get("decision_id"), "claim_id": verdict.get("claim_id"),
                                     "verdict": verdict.get("verdict"), "source_id": verdict.get("source_id"),
                                     "path": relative(path), "registry_id": identifier, "matched_by": how,
                                     "url": verdict.get("url")})

        for record in records:
            reasons = list(cited.get(record["path"], []))
            for model in cost_refs.get(record["path"], []):
                for line in cost_lines:
                    if (folder / line["path"]).resolve() == model:
                        reasons.append((line["anchor"],
                                        f"cost model {line['path']} line {line['line']}: anchor {line['anchor']}"))
            for verdict in verdicts:
                if verdict["decision_id"] == record["decision_id"]:
                    reasons.append((verdict["registry_id"],
                                    f"verdict {verdict['claim_id']} in {verdict['path']}: {verdict['registry_id']}"))
            if reasons:
                citing.append({**record, "registry_ids": sorted({identifier for identifier, _ in reasons}),
                               "cited_in": [text for _, text in reasons]})

    return {"registry_ids": sorted(ids), "unknown_ids": unknown, "deadlines": deadlines,
            "eval_cases": cases, "decision_records_in_folder": records, "cost_lines": cost_lines,
            "verdicts": verdicts, "decision_records_citing": citing, "not_read": not_read,
            "folder": str(folder) if folder is not None else None,
            "folder_names_not_searched": sorted(SKIP_DIRS) if folder is not None else []}


def render(result: dict) -> str:
    lines = ["Registry entries: " + (", ".join(result["registry_ids"]) or "(none known)")]
    if result["unknown_ids"]:
        lines.append("Not in the registry: " + ", ".join(result["unknown_ids"]))
    lines.append(f"\nDeadlines read from them ({len(result['deadlines'])}):")
    for d in result["deadlines"]:
        source = d["source"]
        if d.get("listed_because_of"):
            source += ", whose dates come from " + " and ".join(d["listed_because_of"])
        lines.append(f"  {d['date']}  {d['id']}: {d['description']}  [{source}]")
    if not result["deadlines"]:
        lines.append("  none")
    lines.append(f"\nEval cases whose answer key rests on them ({len(result['eval_cases'])}):")
    lines += [f"  case {c['case']} ({c['kind']}): {c['input']}  -> expected {c['expected']}  "
              f"[{', '.join(c['registry_ids'])}; named in {', '.join(c.get('found_in', []))}]"
              for c in result["eval_cases"]] or ["  none"]
    if result.get("folder") is None:
        lines.append("\nNo folder was searched for decision records, cost models or reports.")
    else:
        lines.append(f"\nSearched {result['folder']} (not inside folders named "
                     f"{', '.join(result['folder_names_not_searched'])}).")
    lines.append(f"\nVerdicts in this folder's reports that cite them ({len(result['verdicts'])}):")
    lines += [f"  {v['decision_id']} {v['claim_id']}: {v['verdict']}  "
              f"[{v.get('registry_id', v['source_id'])}"
              f"{', matched by the address it quotes' if v.get('matched_by') == 'url' else ''}]  {v['path']}"
              for v in result["verdicts"]] or ["  none"]
    lines.append(f"\nCost lines anchored to them ({len(result['cost_lines'])}):")
    lines += [f"  {c['path']} line {c['line']}  [{c['anchor']}]" for c in result["cost_lines"]] or ["  none"]
    citing, everything = result.get("decision_records_citing", []), result["decision_records_in_folder"]
    lines.append(f"\nDecision records in this folder that cite them ({len(citing)} of {len(everything)} found):")
    for record in citing:
        lines.append(f"  {record['decision_id']}  {record['path']}")
        lines += [f"      {reason}" for reason in record["cited_in"]]
    if not citing:
        lines.append(f"  none cite these ({len(everything)} decision record(s) found in this folder)"
                     if everything else "  none cite these (no decision record was found in this folder)")
    if result.get("not_read"):
        lines.append(f"\nNOT READ ({len(result['not_read'])}): these files could not be read, "
                     "so what they cite is not in the lists above:")
        lines += [f"  {entry['path']}: {entry['reason']}" for entry in result["not_read"]]
    return "\n".join(lines)


def _fail(message: str) -> int:
    print(f"watch_map: {message}", file=sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Map registry entries to what rests on them.")
    parser.add_argument("--registry-ids", nargs="+")
    parser.add_argument("--suggest", metavar="INBOX_JSON")
    parser.add_argument("--folder", help="the folder that holds the decision records, cost models and reports "
                                         "(required with --registry-ids; there is no default)")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if not args.suggest and not args.registry_ids:
        parser.error("give --registry-ids or --suggest")
    if not args.suggest and not args.folder:
        parser.error("--registry-ids needs --folder: the folder that holds the decision records, cost models "
                     "and reports. Use `--folder .` for the current folder.")
    try:
        registry = load_registry()
    except (OSError, ValueError) as error:
        return _fail(f"the source registry was not read: {error}")
    if args.suggest:
        try:
            items = inbox_items(json.loads(Path(args.suggest).read_text(encoding="utf-8")))
        except OSError as error:
            return _fail(f"{args.suggest} could not be opened ({error.__class__.__name__}: {error})")
        except ValueError as error:
            return _fail(f"{args.suggest} is not an inbox file: {error}")
        try:
            feeds = feed_registry_ids(wf.load_config())
        except (OSError, ValueError, wf.WatchError) as error:
            return _fail(f"watch/feeds.yaml was not read: {error}")
        rows = [{"feed": item.get("feed"), "published": item.get("published"), "title": item.get("title"),
                 "guid": item.get("guid"), "suggested_registry_ids": suggest(item, feeds, registry)} for item in items]
        if args.json:
            print(json.dumps(rows, indent=2))
        else:
            for row in rows:
                print(f"[{row['feed']}] {str(row['title'] or '(no title)')[:80]}\n"
                      f"    guess: {', '.join(row['suggested_registry_ids']) or '(none)'}")
        return 0
    folder = Path(args.folder)
    if not folder.is_dir():
        return _fail(f"--folder {args.folder} is not a folder")
    try:
        result = impact(args.registry_ids, registry, folder=folder)
    except ValueError as error:
        return _fail(str(error))
    print(json.dumps(result, indent=2) if args.json else render(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
