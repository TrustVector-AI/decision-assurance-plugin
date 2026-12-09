"""Add-on source libraries: list them, turn them on or off, and see which supplied copies
are in place.

A library (libraries/<id>.yaml) adds registry entries for one framework: SOC 2, an ISO
standard, a privacy law, and so on. All are off until the user turns them on. Which are
on is the user's setting, kept in the state folder (scripts/state.py), so a published
copy of the plugin ships with none enabled and each user chooses their own.

Some sources are not public: ISO standards and the AICPA SOC 2 guide are sold, and some
official sites cannot be read by a fetch. Their entries carry `user_copy: true`. The user
may put a copy they are entitled to in the library's copies folder, named for the entry
(`<entry-id>.pdf`, `.txt`, `.md` or `.html`). The fact checker reads it there, names it
as the user's copy, and the verdict waits on the user's confirmation.

    python3 -m scripts.libraries list                # every library, on or off
    python3 -m scripts.libraries show soc2           # its entries and what each needs
    python3 -m scripts.libraries enable soc2 dora    # or: enable all
    python3 -m scripts.libraries disable dora        # or: disable all
    python3 -m scripts.libraries copies [soc2]       # supplied copies found and missing
    python3 -m scripts.libraries list --json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from schemas import yamlsafe
from schemas.registry import (ENABLED_FILE, available_libraries, enabled_libraries,
                              load_library)
from scripts import state

COPY_SUFFIXES = (".pdf", ".txt", ".md", ".html", ".htm")


def copies_dir(library_id: str) -> Path:
    return state.path("library-copies", library_id)


def find_copy(library_id: str, entry_id: str) -> Path | None:
    folder = copies_dir(library_id)
    for suffix in COPY_SUFFIXES:
        candidate = folder / f"{entry_id}{suffix}"
        if candidate.is_file():
            return candidate
    return None


def _save(ids: list[str]) -> Path:
    target = state.path(*ENABLED_FILE)
    target.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# Add-on libraries this user has turned on (python3 -m scripts.libraries).",
             "enabled:"] + [f"- {item}" for item in ids]
    text = "\n".join(lines) + "\n" if ids else "\n".join(lines[:1]) + "\nenabled: []\n"
    target.write_text(text, encoding="utf-8")
    return target


def _resolve(names: list[str]) -> list[str]:
    known = available_libraries()
    if names == ["all"]:
        return list(known)
    unknown = [name for name in names if name not in known]
    if unknown:
        raise ValueError(f"no such library: {', '.join(unknown)}. Known: {', '.join(known)}")
    return names


def enable(names: list[str]) -> list[str]:
    ids = enabled_libraries()
    for name in _resolve(names):
        load_library(available_libraries()[name])          # refuse a broken library
        if name not in ids:
            ids.append(name)
    _save(ids)
    return ids


def disable(names: list[str]) -> list[str]:
    drop = set(_resolve(names))
    ids = [item for item in enabled_libraries() if item not in drop]
    _save(ids)
    return ids


def summary() -> list[dict]:
    on = enabled_libraries()
    rows = []
    for library_id, path in available_libraries().items():
        library = load_library(path)
        needs = [e.id for e in library.entries if e.user_copy]
        rows.append({"library": library_id, "title": library.title, "enabled": library_id in on,
                     "entries": len(library.entries), "user_copies": needs,
                     "copies_found": [e for e in needs if find_copy(library_id, e)]})
    return rows


def show(library_id: str) -> dict:
    library = load_library(available_libraries()[_resolve([library_id])[0]])
    return {
        "library": library.library, "title": library.title, "publisher": library.publisher,
        "description": library.description, "covers": library.covers,
        "guidance": library.guidance,
        "enabled": library.library in enabled_libraries(),
        "copies_folder": str(copies_dir(library.library)),
        "entries": [{"id": e.id, "title": e.title, "tier": e.tier, "url": e.url, "access": e.access,
                     "doc_version": e.doc_version, "last_verified": str(e.last_verified or ""),
                     "user_copy": e.user_copy,
                     "copy_found": str(find_copy(library.library, e.id) or "") if e.user_copy else None}
                    for e in library.entries],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="scripts.libraries", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p_list = sub.add_parser("list")
    p_list.add_argument("--json", action="store_true")
    p_show = sub.add_parser("show")
    p_show.add_argument("library")
    for name in ("enable", "disable"):
        p = sub.add_parser(name)
        p.add_argument("libraries", nargs="+", help="library ids, or 'all'")
    p_copies = sub.add_parser("copies")
    p_copies.add_argument("library", nargs="?")
    args = parser.parse_args(argv)
    try:
        if args.command == "list":
            rows = summary()
            if args.json:
                print(json.dumps(rows, indent=2))
            else:
                for row in rows:
                    copies = (f"; supplied copies {len(row['copies_found'])}/{len(row['user_copies'])}"
                              if row["user_copies"] else "")
                    print(f"[{'on ' if row['enabled'] else 'off'}] {row['library']:<11} "
                          f"{row['title']} ({row['entries']} sources{copies})")
                print(f"Settings: {state.path(*ENABLED_FILE)}")
        elif args.command == "show":
            print(json.dumps(show(args.library), indent=2))
        elif args.command == "enable":
            print("enabled: " + (", ".join(enable(args.libraries)) or "none"))
        elif args.command == "disable":
            print("enabled: " + (", ".join(disable(args.libraries)) or "none"))
        elif args.command == "copies":
            ids = [args.library] if args.library else list(available_libraries())
            for library_id in _resolve(ids):
                library = load_library(available_libraries()[library_id])
                for entry in (e for e in library.entries if e.user_copy):
                    found = find_copy(library_id, entry.id)
                    print(f"{library_id}/{entry.id}: {found or 'missing'}"
                          + ("" if found else f"  (put it at {copies_dir(library_id)}/{entry.id}.pdf)"))
    except (ValueError, KeyError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
