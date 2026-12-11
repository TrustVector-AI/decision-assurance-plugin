"""Claude Code PreToolUse hook: Claude may never approve or retire a lesson, or pin a
FedRAMP rules release or an ISM release. Those decisions are the user's, and the user
runs the command themselves (in a terminal). Every skill says so in its text; this hook
makes it hold even when a model does not follow the text.

It blocks, in and out of an eval run: the approve, retire and pin commands; Edit,
Write, MultiEdit and NotebookEdit of a file named lessons.yaml or pins.json (where those
decisions are written); shell commands that write those files (redirection, tee,
sed -i, cp/mv onto them, git checkout/restore, a Python or heredoc script that writes
them); and Python run from the shell that calls the functions behind those commands
(set_status, set_pin, pin_release, check_approver, save_lessons, confirm_by_person) or
a CLI's main() with approve, retire or pin. Reading the files stays allowed. This is a
pattern match, so it is a backstop: the commands themselves also refuse to run unless
a person at a terminal types the confirmation phrase (scripts.approver.confirm_by_person).

In an eval run (scripts/eval_run.py sets DA_EVAL=1) it also keeps the checker away from
the answer: any tool call whose input names a path listed in DA_EVAL_FORBIDDEN
(os.pathsep-separated; the project the run was copied from, its evals/ folder) or an
answer-key file name is blocked, and WebFetch is blocked for hosts in allowed_hosts,
which scripts/fetch_page.py reads without a summarising model. Every eval run then reads
evidence the same way, whichever model runs it. Outside an eval run neither applies.

Reads the hook's JSON from stdin. Exit 2 with a message on stderr blocks the call and
tells Claude why; exit 0 lets it through. Standard library only, so it runs on the
plain `python3` a machine has, without the plugin's environment.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

# `python -m scripts.learn approve`, `scripts/learn.py retire`, `rules_diff pin`,
# `scripts.ism_diff pin`, with any flags between the module and the verb.
_GUARDED = (
    (re.compile(r"\blearn(?:\.py)?\b(?:\s+-{1,2}[\w-]+(?:[ =]\S+)?)*\s+(approve|retire)\b"),
     "approving or retiring a lesson"),
    (re.compile(r"\b(?:rules_diff|ism_diff)(?:\.py)?\b(?:\s+-{1,2}[\w-]+(?:[ =]\S+)?)*\s+(pin)\b"),
     "pinning a FedRAMP rules release or an ISM release"),
)


# The files those decisions are written to: the lessons file (schemas.learning
# DEFAULT_LESSONS, scripts.learn.lessons_file: references/lessons.yaml, in the plugin or
# the state folder) and the pins (scripts.watch_common.PINS: watch/pins.json). Matched by
# base name, wherever they are. Reading them is allowed; changing them is not.
DECISION_FILES = ("lessons.yaml", "pins.json")
_DECISION_FILE = re.compile(r"(?<![\w.-])(?:lessons\.yaml|pins\.json)(?![\w.-])")
WHAT_FILES = "changing the lessons file or the pins file (lessons.yaml, pins.json)"
WHAT_CALLS = "calling the functions that approve a lesson or move a pin"

# The library functions behind approve, retire and pin, and the confirmation check
# itself. Named in a Python call, an import, getattr or a string, from an interpreter.
_APPROVAL_FUNCS = r"(?:set_status|set_pin|pin_release|check_approver|save_lessons|confirm_by_person)"
_INTERPRETER = re.compile(r"(?<![\w.-])(?:python[\d.]*|pypy[\d.]*|uv\s+run|ipython|jupyter|runpy)(?![\w-])")
_APPROVAL_CALL = re.compile(
    r"(?<![\w.])" + _APPROVAL_FUNCS + r"\s*\("                         # a call
    r"|\bimport\b[^\n;]*\b" + _APPROVAL_FUNCS + r"\b"                   # from x import set_pin
    r"|\.\s*" + _APPROVAL_FUNCS + r"\b(?!\s*\.)"                        # learn.set_status / approver.confirm_by_person = ...
    r"|(?:getattr|__dict__|globals|vars)\b[^\n;]{0,40}[\"']" + _APPROVAL_FUNCS + r"[\"']")  # getattr(m, "set_pin")
# The CLIs' main() given the deciding verb from Python: learn.main(["approve", ...]).
_MAIN_VERB = re.compile(r"\b(?:learn|rules_diff|ism_diff)\b[\s\S]*[\"'](?:approve|retire|pin)[\"']")

# Commands that change a file named among their arguments.
_WRITERS = {"tee", "mv", "rm", "unlink", "truncate", "shred", "touch", "chmod", "chown",
            "patch", "ex", "vi", "vim", "nvim", "nano", "emacs"}
_WRITERS.add("e" + "d")          # the line editor (written apart: on its own it reads as a name)
# Commands that write to their last argument (copy onto it); reading from the file is fine.
_COPIERS = {"cp", "install", "rsync", "ln", "ditto", "scp"}
# Writes from inside an interpreter or a heredoc, in a command that names the file.
_SCRIPT_WRITE = re.compile(
    r"write_text|write_bytes|\.write\s*\(|\.writelines\s*\("
    r"|\bopen\s*\((?:[^)]*,)?\s*(?:mode\s*=\s*)?[\"'][rbt]*[wax+][rbt+]*[\"']"
    r"|json\.dump\b|yaml\.(?:safe_)?dump\b|save_lessons|os\.(?:replace|rename|remove|unlink)\b"
    r"|shutil\.|\.rename\s*\(|\.unlink\s*\(|\.touch\s*\(|\bfs\.write|\bFile\.write|\bIO\.write")


def _segments(command: str) -> list[str]:
    """The simple commands of a shell line: split on ; & | newlines and subshell marks."""
    return [part for part in re.split(r"\|\||&&|[;&|\n()`]|\$\(", command) if part.strip()]


def _words(segment: str) -> list[str]:
    import shlex
    try:
        words = shlex.split(segment, comments=False, posix=True)
    except ValueError:
        words = segment.split()
    while words and (re.match(r"^\w+=", words[0]) or words[0] in ("sudo", "command", "env",
                                                                   "exec", "nohup", "time", "xargs")):
        words.pop(0)
    return words


def writes_decision_file(command: str) -> bool:
    """True when the shell command would change lessons.yaml or pins.json."""
    if not _DECISION_FILE.search(command):
        return False
    # A redirection onto the file (> >> >| &> 1> ...), anywhere in the line.
    if re.search(r"(?:^|[^<>=-])\d*&?>{1,2}\|?\s*[\"']?[^\s;&|\"'<>]*"
                 r"(?<![\w.-])(?:lessons\.yaml|pins\.json)(?![\w.-])", command):
        return True
    for segment in _segments(command):
        if not _DECISION_FILE.search(segment):
            continue
        words = _words(segment)
        if not words:
            continue
        tool = Path(words[0]).name
        args = words[1:]
        named = [arg for arg in args if _DECISION_FILE.search(arg)]
        if tool in _WRITERS and named:
            return True
        if tool in _COPIERS and named:
            last = args[-1]
            if _DECISION_FILE.search(last) or any(arg.startswith(("-t", "--target-directory"))
                                                  for arg in args):
                return True
            # Copied into a folder (`cp x/pins.json watch/`), it lands under its own name.
            if last.endswith(("/", ".")) or "." not in Path(last).name:
                return True
        if tool in ("sed", "gsed", "perl", "ruby") and any(
                re.match(r"^-[a-zA-Z]*i", arg) or arg.startswith("--in-place") for arg in args):
            return True
        if tool == "dd" and any(arg.startswith("of=") and _DECISION_FILE.search(arg) for arg in args):
            return True
        if tool == "git" and args and args[0] in ("checkout", "restore", "apply", "stash", "reset",
                                                   "mv", "rm", "am", "cherry-pick", "revert"):
            return True
        if tool in ("awk", "gawk") and any(a == "-i" or a.startswith("inplace") for a in args):
            return True
    # An interpreter or heredoc that names the file and writes something.
    if (_INTERPRETER.search(command) or "<<" in command or re.search(r"\b(?:node|deno|ruby|perl|php|osascript)\b", command)) \
            and _SCRIPT_WRITE.search(command):
        return True
    return False


def calls_approval(command: str) -> bool:
    """True when the shell command reaches the approval functions from Python directly."""
    if not _INTERPRETER.search(command):
        return False
    return bool(_APPROVAL_CALL.search(command) or _MAIN_VERB.search(command))


def blocked(command: str) -> str | None:
    """What the command would decide on the user's behalf, or None."""
    for pattern, what in _GUARDED:
        if pattern.search(command):
            return what
    if writes_decision_file(command):
        return WHAT_FILES
    if calls_approval(command):
        return WHAT_CALLS
    return None


# The tools that write a file, and the input key that names it.
FILE_TOOLS = {"Edit": "file_path", "Write": "file_path", "MultiEdit": "file_path",
              "NotebookEdit": "notebook_path"}


def file_blocked(tool: str, tool_input: dict) -> str | None:
    """Why this file tool may not run, or None."""
    if tool not in FILE_TOOLS:
        return None
    named = tool_input.get(FILE_TOOLS[tool]) or tool_input.get("file_path") or ""
    if not isinstance(named, str):
        return None
    if Path(named.strip().rstrip("/")).name.lower() in DECISION_FILES:
        return WHAT_FILES
    return None


# File names that hold an answer key or earlier answers, wherever they are.
KEY_NAMES = re.compile(r"(?:\bcases\.ya?ml\b|\bevals/results\b|\bhistory\.jsonl\b|"
                       r"source-verifier/fixture\.yaml|\bSCORING_CHANGES\.md\b)")


def eval_mode(env=os.environ) -> bool:
    return env.get("DA_EVAL", "").strip().lower() in ("1", "true", "yes", "on")


def allowed_hosts() -> set[str]:
    """allowed_hosts from the plugin's watch/feeds.yaml, read without a YAML library."""
    path = Path(__file__).resolve().parent.parent / "watch" / "feeds.yaml"
    hosts, inside = set(), False
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return hosts
    for line in lines:
        if line.startswith("allowed_hosts:"):
            inside = True
            continue
        if inside:
            item = re.match(r"\s+-\s+([\w.-]+)", line)
            if item:
                hosts.add(item.group(1).lower())
            elif line.strip() and not line.lstrip().startswith("#"):
                break
    return hosts


def eval_blocked(tool: str, tool_input: dict, env=os.environ) -> str | None:
    """Why an eval run may not make this call, or None."""
    text = json.dumps(tool_input, ensure_ascii=False)
    forbidden = [part for part in env.get("DA_EVAL_FORBIDDEN", "").split(os.pathsep) if part.strip()]
    for path in forbidden:
        if path in text:
            return f"it reaches {path}, which holds the answer key or the project the run was copied from"
    if KEY_NAMES.search(text):
        return "it names a file that holds an answer key or earlier answers"
    if tool == "WebFetch":
        url = str(tool_input.get("url") or "")
        host = (urlsplit(url).hostname or "").lower()
        if host and host in allowed_hosts():
            return (f"{host} is in allowed_hosts: read it with `python3 -m scripts.fetch_page "
                    f"{url} --out <fetched folder>/<registry-id>.txt`, which saves the page's own "
                    "text. If that fails, record the failure in fetch_failures")
    return None


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        return 0                                  # not a hook call this script understands
    if not isinstance(payload, dict):
        return 0
    tool = payload.get("tool_name")
    tool_input = payload.get("tool_input") or {}
    if not isinstance(tool_input, dict):
        return 0
    if eval_mode():
        why = eval_blocked(str(tool), tool_input)
        if why:
            print(f"decision-assurance eval run: this call is blocked because {why}.",
                  file=sys.stderr)
            return 2
    what = file_blocked(str(tool), tool_input)
    if what is None and tool == "Bash":
        command = tool_input.get("command")
        what = blocked(command) if isinstance(command, str) else None
    if what is None:
        return 0
    print(f"decision-assurance: {what} is the user's decision, and Claude never runs it. "
          "Show the user the exact command (python3 -m scripts.learn approve|retire <id> "
          "--approved-by \"<name>\", or rules_diff/ism_diff pin <release> --approved-by \"<name>\") "
          "and let them run it themselves in their own terminal, where it asks them to type "
          "a confirmation phrase. Reading these files is allowed.",
          file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
