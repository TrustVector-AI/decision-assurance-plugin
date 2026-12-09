"""Record that unchanged registry entries were re-verified today. No network.

    uv run python -m scripts.registry_update <absolute path>/reports/_refresh/<date>/fetched --date 2026-12-12

Runs the same comparison as scripts.registry_check, then sets `last_verified` to the
given date for entries whose status is `unchanged`, and for nothing else. It never
changes a hash, a quote, a version label, a URL or an access value: a changed or
broken source is listed for the user and left exactly as it was.

Exit code: 0 if every fetched entry was unchanged, 10 if any needs review, 1 on error.
"""

from __future__ import annotations

import argparse
import datetime
import os
import re
import sys
from pathlib import Path

from schemas.registry import DEFAULT_REGISTRY, load_registry
from scripts import state
from scripts.registry_check import MEANING, NO_BASELINE, UNCHANGED, check, load_fetched


def set_last_verified(text: str, entry_ids: list[str], date: datetime.date) -> tuple[str, list[str]]:
    """Rewrite the last_verified line inside each named entry's block. Returns the new
    text and the ids actually updated."""
    lines = text.split("\n")
    wanted = set(entry_ids)
    updated: list[str] = []
    current: str | None = None
    for index, line in enumerate(lines):
        match = re.match(r"^- id: (\S+)\s*$", line)
        if match:
            current = match.group(1).strip("'\"")
            continue
        if re.match(r"^\S", line):          # a new top-level key ends the entry list
            current = None
            continue
        if current in wanted and re.match(r"^  last_verified:", line):
            lines[index] = f"  last_verified: '{date.isoformat()}'"
            updated.append(current)
            wanted.discard(current)
    return "\n".join(lines), updated


def update(registry_path: str | Path, fetched: dict[str, str], date: datetime.date,
           out_path: str | Path | None = None) -> dict:
    """Read the registry at registry_path; write the result to out_path (default: the same file)."""
    path = Path(registry_path)
    out = Path(out_path) if out_path else path
    today = datetime.datetime.now(datetime.timezone.utc).date()
    if date > today + datetime.timedelta(days=1):
        raise ValueError(f"{date.isoformat()} is in the future. A source cannot have been "
                         "verified on a day that has not happened.")
    registry = load_registry(path, libraries=False)   # writes the core file only
    results = check(registry, fetched)
    unchanged = [r.id for r in results if r.status == UNCHANGED]
    new_text, updated = set_last_verified(path.read_text(encoding="utf-8"), unchanged, date)
    if updated:
        # Validate the new text before it replaces the registry, so a bad rewrite can
        # never be left on disk.
        out.parent.mkdir(parents=True, exist_ok=True)
        draft = out.with_name(out.name + ".draft")
        draft.write_text(new_text, encoding="utf-8")
        try:
            load_registry(draft, libraries=False)
        except Exception:
            draft.unlink(missing_ok=True)
            raise
        os.replace(draft, out)
    return {
        "date": date.isoformat(),
        "updated": updated,
        "review": [
            {"id": r.id, "status": r.status, "missing_quotes": r.missing_quotes}
            for r in results
            if r.needs_review
        ],
        "unreadable": [r.id for r in results if r.status == NO_BASELINE],
    }


def render(result: dict) -> str:
    out = [f"last_verified set to {result['date']} for {len(result['updated'])} unchanged entries."]
    if result["review"]:
        out.append(f"{len(result['review'])} entries need the user's review and were NOT changed:")
        for item in result["review"]:
            out.append(f"  {item['id']:<28} {item['status']:<14} {MEANING[item['status']]}")
            for quote in item["missing_quotes"]:
                out.append(f"      missing quote: {quote!r}")
    else:
        out.append("No entry needs review.")
    if result["unreadable"]:
        out.append(
            "Still restricted or unreachable, not changed: " + ", ".join(result["unreadable"])
        )
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Mark unchanged registry entries as re-verified.")
    parser.add_argument("fetched", help="JSON file (id -> text) or directory of <id>.txt")
    parser.add_argument("--date", default=None, help="YYYY-MM-DD (default: today)")
    parser.add_argument("--registry", default=str(DEFAULT_REGISTRY))
    args = parser.parse_args(argv)
    try:
        date = datetime.date.fromisoformat(args.date) if args.date else datetime.date.today()
        # The default registry is written to the state folder, never into an installed copy.
        out = (state.path("references", "source-registry.yaml")
               if args.registry == str(DEFAULT_REGISTRY) else None)
        known = {entry.id for entry in load_registry(args.registry, libraries=False).entries}
        result = update(args.registry, load_fetched(args.fetched, known), date, out)
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(render(result))
    return 10 if result["review"] else 0


if __name__ == "__main__":
    sys.exit(main())
