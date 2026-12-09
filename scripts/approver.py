"""Who approves: the person the skills ask, and whose name goes on pins and lessons.

By default the skills say "the user". A name can be set once, at setup, and changed or
cleared at any time. It is a per-person setting, kept outside the plugin folder so an
update of the plugin never loses it:

    ~/.config/decision-assurance/settings.json    (DA_CONFIG_DIR overrides the folder)

    python3 -m scripts.approver               # print the name, or "the user"
    python3 -m scripts.approver --json        # {"name": ..., "set": ..., "asked": ..., "path": ...}
    python3 -m scripts.approver set "Jane Doe"
    python3 -m scripts.approver keep-default  # answer "the user" and stop being asked
    python3 -m scripts.approver clear         # forget the name and the answer

The name never decides anything by itself: pins and lessons still need a person to
type `--approved-by` (or `--confirmed-by`), and a name that describes an assistant is
refused there and here. Standard library only.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

ENV = "DA_CONFIG_DIR"
DEFAULT = "the user"
FILE = "settings.json"
# The one test, used by setup here, by lessons (scripts.learn) and by pins
# (scripts.watch_common): is this the name of a person? It refuses an empty name, the
# default ("the user"), a placeholder copied from the documentation, and a name that
# describes an assistant or a tool. It is a deny-list, so it cannot prove that a person
# typed the name; it stops the answers an assistant or a pasted example would give.
_LETTER = r"(?<![a-z])"          # with (?![a-z]): a whole word, where a digit or "_" also ends it
_END = r"(?![a-z])"
_ARTICLE = r"(?:the|an?|my|your|our)\s+"
_NOT_A_NAME = re.compile(r"[<>]|\bexample\b|\byour name\b|\btbd\b|\bn/a\b", re.I)
_DEFAULTS = {"the user", "user", "a user", "me"}
# Refused wherever they appear. "Claude" is a person's given name, so it is refused only
# on its own, with a product word after it, or after "by" ("typed by Claude").
_TOOL = re.compile(
    _LETTER + r"(?:chatgpt|gpt|codex|cursor|copilot|openai|anthropic|sonnet|opus|haiku|chatbot"
    r"|assistants?|agents?|subagents?|llms?)" + _END
    + r"|" + _LETTER + r"claude[\s_-]*(?:code|ai|sonnet|opus|haiku|fable|instant|\d)"
    + r"|" + _LETTER + r"(?:by|via|using)\s+claude" + _END
    + r"|" + _LETTER + _ARTICLE + r"a\.?i\.?" + _END
    + r"|" + _LETTER + r"a\.?i\.?\s+(?:assistant|agent|model|bot|system|tool|helper)" + _END,
    re.I)
# Refused as the whole name (after an article, digits and punctuation are set aside):
# each is also a family or given name ("Walter Model", "Gemini Ganesan", "Ai Weiwei").
_WHOLE = {"claude", "gemini", "model", "bot", "skill", "script"}
# "AI", "ai" and "A.I." on their own are the acronym; "Ai" is a given name.
_AI_ALONE = re.compile(r"AI|ai|[Aa]\.\s?[Ii]\.?")
# The same words written as a common noun, in lower case, describe a tool ("review bot",
# "the fact-check skill"); written with a capital beside another name they are a surname.
_COMMON_NOUN = re.compile(r"(?<![A-Za-z])(?:bot|model|skill|script)(?![A-Za-z])")


def not_a_person(name) -> str | None:
    """Why `name` cannot approve anything, or None when it can be a person's name."""
    if not isinstance(name, str) or not name.strip():
        return "no name was given"
    shown = " ".join(name.split())
    low = shown.lower()
    if not any(char.isalpha() for char in shown):
        return f"'{shown}' is not a name"
    letters = " ".join(re.sub(r"[^a-z\s]", "", low).split())
    if low in _DEFAULTS or letters in _DEFAULTS:
        return f"'{shown}' is not a person's name: give the name of the person who decided"
    if _NOT_A_NAME.search(shown):
        return f"'{shown}' is a placeholder, not a person's name"
    whole = re.sub(r"^" + _ARTICLE, "", letters)
    found = _TOOL.search(shown) or _COMMON_NOUN.search(shown)
    if found or whole in _WHOLE or _AI_ALONE.fullmatch(shown):
        word = found.group(0) if found else shown
        return f"'{shown}' names an assistant or a tool ('{word}'), not a person"
    return None


def config_dir() -> Path:
    named = os.environ.get(ENV, "").strip()
    if named:
        return Path(named).expanduser()
    base = os.environ.get("XDG_CONFIG_HOME", "").strip() or str(Path.home() / ".config")
    return Path(base).expanduser() / "decision-assurance"


def path() -> Path:
    return config_dir() / FILE


def _read() -> dict:
    try:
        data = json.loads(path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write(data: dict) -> None:
    target = path()
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    part.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    part.replace(target)


def name() -> str:
    """The approver's name, or "the user" when none is set."""
    value = _read().get("approver")
    return value.strip() if isinstance(value, str) and value.strip() else DEFAULT


def state() -> dict:
    data = _read()
    value = data.get("approver")
    named = isinstance(value, str) and bool(value.strip())
    return {"name": name(), "set": named, "asked": named or bool(data.get("asked")),
            "path": str(path())}


def set_name(value: str) -> str:
    value = (value or "").strip()
    if not value:
        raise ValueError("give a name, or use keep-default to stay with 'the user'")
    if value.lower() == DEFAULT or not_a_person(value):
        raise ValueError(f"'{value}' is not a person's name. The approver is a person; "
                         "use keep-default to stay with 'the user'.")
    data = _read()
    data.update(approver=value, asked=True)
    _write(data)
    return value


def keep_default() -> None:
    data = _read()
    data.pop("approver", None)
    data["asked"] = True
    _write(data)


def clear() -> None:
    data = _read()
    data.pop("approver", None)
    data.pop("asked", None)
    _write(data)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="scripts.approver", description=__doc__.splitlines()[0])
    parser.add_argument("--json", action="store_true", help="print the setting as JSON")
    sub = parser.add_subparsers(dest="command")
    p_set = sub.add_parser("set", help="set the approver's name")
    p_set.add_argument("name")
    sub.add_parser("keep-default", help="stay with 'the user' and stop being asked")
    sub.add_parser("clear", help="forget the name and the answer")
    args = parser.parse_args(argv)
    try:
        if args.command == "set":
            print(f"approver set to {set_name(args.name)} ({path()})")
        elif args.command == "keep-default":
            keep_default()
            print(f"approver stays '{DEFAULT}' ({path()})")
        elif args.command == "clear":
            clear()
            print(f"approver cleared; the skills say '{DEFAULT}' and setup will ask again ({path()})")
        elif args.json:
            print(json.dumps(state()))
        else:
            print(name())
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
