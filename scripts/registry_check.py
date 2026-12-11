"""Compare freshly fetched source texts with the pinned registry. Never fetches.

Claude fetches the pages and saves the text; this script only hashes and compares.

    uv run python -m scripts.registry_check fetched.json          # JSON object: id -> text
    uv run python -m scripts.registry_check path/to/fetched_dir   # one <id>.txt per source
    uv run python -m scripts.registry_check fetched.json --json
    uv run python -m scripts.registry_check fetched_dir --print-hashes
    uv run python -m scripts.registry_check fetched_dir --only-fetched   # during a fact check

`--only-fetched` reports only the entries whose text was supplied. Use it when a run
fetched a few sources: without it every other readable entry is listed as not-fetched.

Exit codes: 0 nothing to review, 10 something needs review (not a failure: read the
table), 1 error.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path

from schemas.registry import DEFAULT_REGISTRY, SourceRegistry, load_registry

# Status values, most serious first.
QUOTE_MISSING = "quote-missing"      # a pinned quote is gone: the source changed
HASH_CHANGED = "hash-changed"        # text differs but every pinned quote is intact
NEW_TEXT = "new-text"                # entry had no hash before; text is now readable
VERSION_NOT_SEEN = "version-not-seen"  # no hash; quotes present; version label absent
NOT_FETCHED = "not-fetched"          # no text supplied for a readable entry
NO_BASELINE = "no-baseline"          # restricted/unreachable entry, still no text
UNKNOWN_ID = "unknown-id"            # text supplied for an id not in the registry
RULE_RECORD_PREFIX = ("fedramp-rules-", "fedramp-terms-")
# Text taken out of a saved PDF or workbook by scripts.extract_text (doc-<short name>.txt).
EXTRACT_PREFIX = "doc-"
USER_COPY_MARK = ".user-copy"
UNCHANGED = "unchanged"

NEEDS_REVIEW = {QUOTE_MISSING, HASH_CHANGED, NEW_TEXT, VERSION_NOT_SEEN, NOT_FETCHED, UNKNOWN_ID}

MEANING = {
    QUOTE_MISSING: "pinned quote no longer present; treat the source as changed",
    HASH_CHANGED: "text differs, pinned quotes intact; review (may be extraction noise)",
    NEW_TEXT: "previously unreadable entry now has text; review and pin",
    VERSION_NOT_SEEN: "no stored hash, and the version label is not in the text; "
                      "the quotes alone do not show this is the same version",
    NOT_FETCHED: "no fetched text supplied; fetch failed or was skipped",
    NO_BASELINE: "restricted or unreachable; nothing to compare",
    UNKNOWN_ID: "fetched text for an id that is not in the registry",
    UNCHANGED: "hash matches; or no stored hash, every pinned quote present and the "
               "version label (if any) found in the text",
}


def normalize(text: str) -> str:
    """Unicode-normalise and collapse whitespace so layout noise does not move the hash."""
    return " ".join(unicodedata.normalize("NFKC", text).split())


def content_hash(text: str) -> str:
    return "sha256:" + hashlib.sha256(normalize(text).encode("utf-8")).hexdigest()


def missing_quotes(quotes: list[str], text: str) -> list[str]:
    haystack = normalize(text)
    return [quote for quote in quotes if normalize(quote) not in haystack]


@dataclass
class Result:
    id: str
    status: str
    old_hash: str | None = None
    new_hash: str | None = None
    missing_quotes: list[str] = field(default_factory=list)

    @property
    def needs_review(self) -> bool:
        return self.status in NEEDS_REVIEW


def check(registry: SourceRegistry, fetched: dict[str, str]) -> list[Result]:
    """One Result per registry entry, in registry order, then any unknown ids."""
    results: list[Result] = []
    for entry in registry.entries:
        text = fetched.get(entry.id)
        if text is None or not text.strip():
            # A readable source that returned nothing is a failed fetch, whether or not
            # a hash was ever stored. Only a restricted or unreachable one has no baseline.
            readable = entry.access == "ok" or entry.content_hash
            status = NOT_FETCHED if readable else NO_BASELINE
            results.append(Result(entry.id, status, old_hash=entry.content_hash))
            continue
        new_hash = content_hash(text)
        gone = missing_quotes(entry.pinned_quotes, text)
        # A deadline's quote was read from this entry's page: if it has gone, the date
        # may have moved.
        gone += [f"deadline {deadline.id}: {deadline.quote}"
                 for deadline in registry.deadlines
                 if deadline.source == entry.id and deadline.quote
                 and missing_quotes([deadline.quote], text)]
        if gone:
            status = QUOTE_MISSING
        elif entry.content_hash is None:
            # No hash to compare. Pinned quotes from a public excerpt are the baseline,
            # and the version label is the only sign that this is the same version.
            if not entry.pinned_quotes:
                status = NEW_TEXT
            elif entry.doc_version and normalize(entry.doc_version) not in normalize(text):
                status = VERSION_NOT_SEEN
            else:
                status = UNCHANGED
        elif new_hash == entry.content_hash:
            status = UNCHANGED
        else:
            status = HASH_CHANGED
        results.append(Result(entry.id, status, entry.content_hash, new_hash, gone))
    known = {entry.id for entry in registry.entries}
    for extra in sorted(set(fetched) - known):
        results.append(Result(extra, UNKNOWN_ID, new_hash=content_hash(fetched[extra])))
    return results


def load_fetched(path: str | Path, known_ids: set[str] | None = None) -> dict[str, str]:
    """Read fetched texts from a JSON object (id -> text) or a directory of <id>.txt.
    `known_ids` are the registry's ids: a file named for one is always read."""
    source = Path(path)
    if source.is_dir():
        # A saved rule record (fedramp-rules-<RULE-ID>.txt, written by `rules_diff lookup`)
        # or term check (fedramp-terms-<phrase>.txt, by `rules_diff term`) is part of a
        # JSON file, not a registry page: there is nothing to compare. Text extracted from a
        # saved PDF or workbook (doc-<short name>.txt) is not a registry page either. The registry
        # entry fedramp-rules-repo is a page like any other. A copy the user supplied
        # (<id>.user-copy.txt) is that entry's text when no fetched <id>.txt is there.
        found: dict[str, str] = {}
        for p in sorted(source.glob("*.txt")):
            copy = p.stem.endswith(USER_COPY_MARK)
            stem = p.stem[:-len(USER_COPY_MARK)] if copy else p.stem
            if p.name.startswith(RULE_RECORD_PREFIX) and stem not in (known_ids or ()):
                continue
            if p.name.startswith(EXTRACT_PREFIX) and stem not in (known_ids or ()):
                continue
            if not (copy and stem in found):
                found[stem] = p.read_text(encoding="utf-8")
        return found
    data = json.loads(source.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not all(isinstance(v, str) for v in data.values()):
        raise ValueError(f"{path}: expected a JSON object mapping id to text")
    return data


def render(results: list[Result]) -> str:
    width = max((len(r.id) for r in results), default=2)
    lines = [f"{'id':<{width}}  status         meaning", f"{'-' * width}  -------------  -------"]
    for r in results:
        lines.append(f"{r.id:<{width}}  {r.status:<13}  {MEANING[r.status]}")
        for quote in r.missing_quotes:
            lines.append(f"{'':<{width}}    missing quote: {quote!r}")
    review = [r.id for r in results if r.needs_review]
    lines.append("")
    lines.append(
        f"{len(review)} of {len(results)} need review: {', '.join(review)}"
        if review
        else f"All {len(results)} entries unchanged or without a baseline."
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("fetched", help="JSON file (id -> text) or directory of <id>.txt")
    parser.add_argument("--registry", default=str(DEFAULT_REGISTRY))
    parser.add_argument("--json", action="store_true", help="print results as JSON")
    parser.add_argument(
        "--print-hashes", action="store_true", help="print id and hash of each fetched text"
    )
    parser.add_argument(
        "--only-fetched", action="store_true",
        help="report only the entries whose text was supplied (use during a fact check)",
    )
    args = parser.parse_args(argv)
    try:
        registry = load_registry(args.registry)
        fetched = load_fetched(args.fetched, {entry.id for entry in registry.entries})
        if args.print_hashes:
            for key in sorted(fetched):
                print(f"{key}\t{content_hash(fetched[key])}")
            return 0
        results = check(registry, fetched)
        if args.only_fetched:
            results = [r for r in results if r.id in fetched]
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps([asdict(r) for r in results], indent=2))
    else:
        print(render(results))
    return 10 if any(r.needs_review for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
