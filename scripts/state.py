"""Where the plugin keeps what changes as it is used. Standard library only (Python 3.9+).

The state folder holds the files that grow or change during use, in the same layout
as the repo:

- references/lessons.yaml       lessons, proposed and approved
- reports/_learning/            the learning log and review notes
- evals/history.jsonl           eval score history
- watch/                        Regulatory Watch state, inbox, downloaded releases,
                                diffs, digests and pins

DA_STATE_DIR names the state folder. When it is unset and the plugin folder holds a
`.state/` folder (git-ignored), that is the state folder: a personal copy keeps its
pins, lessons and history there, and the published plugin ships without them.
Otherwise the state folder is the plugin folder itself. DA_NO_LOCAL_STATE=1 ignores
`.state/` (the test suite sets it, so it never reads a person's state).

An installed copy of the plugin is replaced on every update and may be read-only, so
a session that runs from one sets DA_STATE_DIR to a folder that lasts, outside the plugin.
references/state.md says how. Until it does, the learning log is not written at all
(`learning_kept`): the skills run from the plugin folder, so the log would otherwise land
inside the installed copy and be lost on the next update.

Two files ship with the plugin and also change with use: lessons.yaml and pins.json.
They are read from the state folder when it has them and from the plugin otherwise,
and always written to the state folder. watch/feeds.yaml is read the same way.

    python3 -m scripts.state          # report the state folder; exit 2 if it would not be kept
    python3 -m scripts.state --dir    # print only the state folder's path
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ENV = "DA_STATE_DIR"
PLUGIN_ROOT = Path(__file__).resolve().parent.parent


LOCAL = PLUGIN_ROOT / ".state"
NO_LOCAL_ENV = "DA_NO_LOCAL_STATE"


def env_set() -> bool:
    return bool(os.environ.get(ENV, "").strip())


def local_active() -> bool:
    """True when DA_STATE_DIR is unset and the plugin folder has its own .state/ folder."""
    off = os.environ.get(NO_LOCAL_ENV, "").strip().lower() in ("1", "true", "yes", "on")
    return not env_set() and not off and LOCAL.is_dir()


def is_set() -> bool:
    """True when state goes to a folder of its own (DA_STATE_DIR, or the plugin's .state/)."""
    return env_set() or local_active()


def root() -> Path:
    """The state folder: DA_STATE_DIR when set, else the plugin's .state/ when it has
    one, else the plugin folder."""
    value = os.environ.get(ENV, "").strip()
    if value:
        return Path(value).expanduser().resolve()
    return LOCAL if local_active() else PLUGIN_ROOT


def path(*parts: str) -> Path:
    """A path in the state folder. Use it for every file a script writes."""
    return root().joinpath(*parts)


def shipped(*parts: str) -> Path:
    """Where to read a file the plugin ships and use may change: the state folder's
    copy when there is one, else the plugin's own."""
    own = path(*parts)
    return own if own.exists() else PLUGIN_ROOT.joinpath(*parts)


def learning_dir() -> Path:
    """The learning log's folder. Unset, it stays relative to the working directory
    (the skills run from the plugin root), as it always has. Callers that write there
    by default ask `learning_kept()` first."""
    return path("reports", "_learning") if is_set() else Path("reports") / "_learning"


def learning_kept() -> bool:
    """False when no state folder is set and the plugin folder is not a git checkout:
    an installed copy, where the default log folder is inside the copy itself and the
    next update replaces it. Nothing is written to the default folder then."""
    return is_set() or (PLUGIN_ROOT / ".git").exists()


def describe() -> dict:
    folder = root()
    exists = folder.is_dir()
    writable = exists and os.access(folder, os.W_OK)
    git_checkout = (PLUGIN_ROOT / ".git").exists() if not env_set() else (folder / ".git").exists()
    problems = []
    named = os.environ.get(ENV, "").strip()
    if named and not Path(named).expanduser().is_absolute():
        problems.append(f"{ENV} is '{named}', which is not an absolute path: it would mean a different "
                        "folder in every working directory. Give the full path")
    if folder.is_file():
        problems.append(f"{folder} is a file, not a folder")
    elif not exists:
        problems.append(f"{folder} does not exist")
    elif not writable:
        problems.append(f"{folder} is not writable")
    if env_set() and (folder == PLUGIN_ROOT or PLUGIN_ROOT in folder.parents) and not (PLUGIN_ROOT / ".git").exists():
        problems.append(f"{folder} is inside the plugin folder, which is not a git checkout: this looks "
                        "like an installed copy, so what is saved there can be lost on the next "
                        "update. Name a folder outside the plugin")
    if not env_set() and not git_checkout:
        problems.append("DA_STATE_DIR is unset and the plugin folder is not a git checkout: this "
                        "looks like an installed copy, so lessons, eval history and watch state "
                        "saved here can be lost on the next update")
    return {
        "state_dir": str(folder),
        "set_by": (ENV if env_set() else "the plugin's .state folder" if local_active()
                   else "plugin folder (DA_STATE_DIR unset)"),
        "plugin_root": str(PLUGIN_ROOT),
        "git_checkout": git_checkout,
        "writable": writable,
        "kept": not problems,
        "problems": problems,
    }


def main(argv: list | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args == ["--dir"]:
        print(root())
        return 0
    if args:
        print("usage: python3 -m scripts.state [--dir]", file=sys.stderr)
        return 1
    info = describe()
    print(json.dumps(info, indent=2))
    if not info["kept"]:
        print("State would not be kept. See references/state.md.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
