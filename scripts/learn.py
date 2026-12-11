"""The learning loop: lessons, an event log, eval history, forecast calibration.

    uv run python -m scripts.learn brief <skill>          lessons a skill reads before it starts
    uv run python -m scripts.learn log --skill S --check C --result fail --detail "..." \
        [--cause K] [--run-kind production|eval|test|bench|synthetic] [--model M] \
        [--cli-version V] [--case-id N]
    uv run python -m scripts.learn correct --skill S --ref E7 --was X --should-be Y \
        --because "..." --confirmed-by "<your name>"            the user corrected a result
    uv run python -m scripts.learn propose --skill S --observed ... --evidence ... \
        --cause ... --rule ... --effect tighten|change [--guard-kind K --guard-ref R]
    uv run python -m scripts.learn approve L-003 --approved-by "<your name>"
    uv run python -m scripts.learn retire L-003 --approved-by "<your name>" --reason "..."
    uv run python -m scripts.learn review [--include-eval]  what the log says should change
    uv run python -m scripts.learn trend                   last eval run against the one before
    uv run python -m scripts.learn calibration             forecasts against recorded actuals

Nothing here edits a skill, an answer key, the registry or a pin. It records, measures
and proposes. A lesson of either effect applies only once a named person has approved it:
`--approved-by` and `--confirmed-by` take that person's name, and a placeholder, the
default "the user" or the name of an assistant or a tool is refused. `approve` and
`retire` are run by that person, in their own terminal: they ask the person to type the
confirmation phrase (`approve L-003`, `retire L-003`) and refuse to run without a
terminal (scripts.approver.confirm_by_person). Claude shows the command; it never runs
it. No network access.

Provenance. Every logged event carries where it came from: `run_kind` (production, eval,
test, bench or synthetic; from --run-kind, else env DA_RUN_KIND, else "production"),
`model_id` (--model or DA_MODEL), `cli_version` (--cli-version or DA_CLI_VERSION),
`case_id` (--case-id or DA_CASE_ID), `skill_hash` (`fingerprint()` of the plugin that
logged it) and, for a fetch problem, a `cause` from a closed list (FETCH_CAUSES: the
fetch_page failure kinds refused, not-found, timeout, empty, not-allowed, error, plus
network-disabled for a deliberately offline run and extractor-bug for our own script
mis-reading a page; `other` for anything else). An unknown cause or run kind is refused.
Events written before these fields existed are never rewritten: when read, a missing
run_kind and fetch cause are inferred from the run path and detail text and marked
`run_kind_inferred` / `cause_inferred` (`with_provenance`).

Attribution before proposing. `review` counts recurrence only over production events
(and eval events with --include-eval); unknown, test, bench and synthetic events are set
aside and their numbers shown. Fetch problems are grouped by (host, cause). Each group
is attributed: instrumentation (our script failed: a bug ticket), environment (the site
refused, timed out, was empty or the run was offline: source availability), model_change
(seen on some recorded models only), spec or agent. Only agent and spec groups are put
forward as candidate lessons. Bug tickets are listed from every event, whatever its run
kind, the first time they are seen: a bug in our own script needs no recurrence.

Ablation. `record_ablation` appends a per-lesson, per-model measurement (eval runs with
and without the lesson) to evals/ablation.jsonl in the state folder, never to the lessons
file; `review` shows it per lesson, or "not measured".

Exit codes: 0 ok, 1 error, 3 `trend` found a case that used to pass and now fails.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import yaml

from schemas import yamlsafe
from pydantic import ValidationError

from scripts import state
from schemas.learning import (
    DEFAULT_LESSONS,
    SKILLS,
    Guard,
    Lesson,
    LessonBook,
    OutcomeLog,
    load_lessons,
    save_lessons,
)

ROOT = Path(__file__).resolve().parent.parent
EVENTS = state.learning_dir() / "events.jsonl"
HISTORY = state.path("evals", "history.jsonl")
ABLATION = state.path("evals", "ablation.jsonl")
REVIEW_DIR = state.learning_dir()
RESULTS = ("pass", "fail", "corrected")
RUN_KINDS = ("production", "eval", "test", "bench", "synthetic")
# The fetch_page failure kinds, plus two that only a person or a harness can tell apart:
# a run that was offline on purpose, and our own script mis-reading a page it got.
FETCH_CAUSES = ("refused", "not-found", "timeout", "empty", "not-allowed", "error",
                "network-disabled", "extractor-bug")
CAUSES = FETCH_CAUSES + ("other",)
# The site, not the agent: nothing a lesson could teach the skill would change these.
ENVIRONMENT_CAUSES = frozenset({"refused", "timeout", "not-found", "network-disabled", "empty"})
ATTRIBUTIONS = ("instrumentation", "environment", "model_change", "spec", "agent")
LESSON_ATTRIBUTIONS = ("agent", "spec")
# A problem seen in this many separate runs, with no lesson that answers it, is a
# candidate lesson. One correction from the user is enough on its own.
REPEAT_THRESHOLD = 2
FETCH_FAILURE_THRESHOLD = 3
MIN_OUTCOMES = 5


def now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------- events

_not_kept_said = False


def not_kept() -> bool:
    """True, after saying so once, when the default log folder must not be written: an
    installed copy with no state folder (scripts/state.py, `learning_kept`)."""
    global _not_kept_said
    if state.learning_kept():
        return False
    if not _not_kept_said:
        _not_kept_said = True
        print("learning log not kept: this is an installed copy of the plugin and no state folder "
              "is set, so nothing was written (it would be lost on the next update). Set "
              "DA_STATE_DIR to a folder outside the plugin; references/state.md says how.",
              file=sys.stderr)
    return True


def log_event(
    skill: str,
    check: str,
    result: str,
    detail: str = "",
    run: str = "",
    path: str | Path = EVENTS,
    count: int = 1,
    when: str | None = None,
    *,
    cause: str | None = None,
    run_kind: str | None = None,
    model_id: str | None = None,
    cli_version: str | None = None,
    skill_hash: str | None = None,
    case_id: str | None = None,
) -> dict | None:
    """Append one event to the log and return it; None when it was not written (the
    default log of an installed copy with no state folder: see `not_kept`).

    Provenance not given here is read from the environment: DA_RUN_KIND (else
    "production"), DA_MODEL, DA_CLI_VERSION, DA_CASE_ID. `skill_hash` defaults to the
    `fingerprint()` of this plugin. `cause` is one of CAUSES or None; anything else, or a
    run kind outside RUN_KINDS, is a ValueError."""
    if result not in RESULTS:
        raise ValueError(f"result must be one of {', '.join(RESULTS)}")
    if cause is not None and cause not in CAUSES:
        raise ValueError(f"cause must be one of {', '.join(CAUSES)}, not '{cause}'")
    run_kind = run_kind or os.environ.get("DA_RUN_KIND", "").strip() or "production"
    if run_kind not in RUN_KINDS:
        raise ValueError(f"run kind must be one of {', '.join(RUN_KINDS)}, not '{run_kind}'")
    if Path(path) == EVENTS and not_kept():
        return None
    if skill_hash is None:
        try:
            skill_hash = fingerprint()
        except OSError:
            skill_hash = None
    event = {"ts": when or now(), "skill": skill, "check": check, "result": result,
             "count": count, "run": run, "detail": detail, "cause": cause,
             "run_kind": run_kind,
             "model_id": model_id or os.environ.get("DA_MODEL") or None,
             "cli_version": cli_version or os.environ.get("DA_CLI_VERSION") or None,
             "skill_hash": skill_hash,
             "case_id": case_id or os.environ.get("DA_CASE_ID") or None}
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(event, ensure_ascii=False) + "\n")
    return event


def read_events(path: str | Path = EVENTS, infer: bool = True) -> list[dict]:
    """The events in the log, oldest first. With `infer`, an event written before the
    provenance fields existed comes back with them inferred (`with_provenance`); the
    file itself is never rewritten."""
    target = Path(path)
    if not target.is_file():
        return []
    events = []
    for number, line in enumerate(target.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError as error:
            raise ValueError(f"{target}:{number}: not JSON ({error.msg})") from error
    return [with_provenance(event) for event in events] if infer else events


# ------------------------------------------------- provenance of events logged before it

# Read off the run path and the detail. An eval run writes under reports/evals/ and the
# agents that ran evals named the run in the detail; a test or scratch run writes under
# a scratchpad or /tmp/.
_EVAL_TEXT = re.compile(r"reports/evals/|\beval(?:s)? run\b|\brun evals\b", re.I)
_TEST_TEXT = re.compile(r"scratchpad|/tmp/|pytest", re.I)
_CAUSE_TEXT = (
    ("extractor-bug", re.compile(r"saved (?:a )?binary pdf as text|\bsaved\b[^;.]*\bas text\b"
                                 r"|extractor bug|mis-?read", re.I)),
    ("network-disabled", re.compile(r"network blocked|no fetch attempted|no request sent"
                                    r"|network (?:disabled|off)", re.I)),
    ("refused", re.compile(r"\b(?:401|403|429)\b|forbidden|refused", re.I)),
    ("not-found", re.compile(r"\b(?:404|410)\b|not found", re.I)),
    ("timeout", re.compile(r"timed out|timeout|no data for \d+\s*s", re.I)),
    ("empty", re.compile(r"\bempty\b|javascript shell|page shell", re.I)),
    ("not-allowed", re.compile(r"not in allowed_hosts|host not allowed", re.I)),
)
# Detail text that names one of the plugin's own scripts failing.
_SCRIPT_FAILURE = re.compile(
    r"\b(?:fetch_page|watch_fetch|rules_diff|ism_diff|eval_score|selfcheck|scripts\.\w+|\w+\.py)\b"
    r"[^;]*?\b(?:crash(?:ed)?|traceback|exception|bug|saved (?:a )?binary|mis-?read)", re.I)


def infer_run_kind(event: dict) -> str:
    """eval, test or unknown, from the run path and the detail of an event that does not
    say what kind of run logged it."""
    run, detail = str(event.get("run") or ""), str(event.get("detail") or "")
    if _EVAL_TEXT.search(run) or _EVAL_TEXT.search(detail) or run.startswith("evals-"):
        return "eval"
    if _TEST_TEXT.search(run) or _TEST_TEXT.search(detail):
        return "test"
    return "unknown"


def cause_candidates(detail: str) -> list[str]:
    """Every fetch cause the detail text names, in the order of _CAUSE_TEXT."""
    return [cause for cause, pattern in _CAUSE_TEXT if pattern.search(detail or "")]


def infer_cause(detail: str) -> str | None:
    """The fetch cause the detail names, or None when it names none or more than one.
    An extractor bug or a deliberately offline run is named even beside other causes:
    the first is a bug in this plugin, the second is not a failure at all."""
    found = cause_candidates(detail)
    for decisive in ("extractor-bug", "network-disabled"):
        if decisive in found:
            return decisive
    return found[0] if len(found) == 1 else None


def with_provenance(event: dict) -> dict:
    """A copy of the event with run_kind, and for a failed fetch its cause, filled in when
    it was logged without them, each marked `..._inferred`. Values it was logged with are
    kept as they are."""
    out = dict(event)
    if out.get("run_kind") not in RUN_KINDS:
        out["run_kind"] = infer_run_kind(out)
        out["run_kind_inferred"] = True
    if out.get("check") == "fetch" and out.get("result") != "pass" and not out.get("cause"):
        detail = str(out.get("detail") or "")
        out["cause"] = infer_cause(detail)
        out["cause_inferred"] = True
        if out["cause"] is None and cause_candidates(detail):
            out["cause_candidates"] = cause_candidates(detail)
    return out


def names_script_failure(event: dict) -> bool:
    return bool(_SCRIPT_FAILURE.search(str(event.get("detail") or "")))


def attribute_event(event: dict) -> str:
    """Whose problem one failed event is (before the model comparison `review` makes)."""
    cause = event.get("cause")
    if cause == "extractor-bug" or names_script_failure(event):
        return "instrumentation"
    if cause in ENVIRONMENT_CAUSES:
        return "environment"
    candidates = event.get("cause_candidates") or []
    if cause is None and candidates and set(candidates) <= ENVIRONMENT_CAUSES:
        return "environment"
    if cause == "not-allowed" or (cause is None and "not-allowed" in candidates
                                  and set(candidates) <= ENVIRONMENT_CAUSES | {"not-allowed"}):
        return "spec"           # the registry's allowed_hosts said no: a spec decision
    return "agent"


def fetch_host(event: dict) -> str:
    """The host a fetch event names: the first word of its detail, as the log command
    asks for ("<host> <what happened>")."""
    words = str(event.get("detail") or "").split()       # the logger writes "" when no detail is given
    if not words:
        return "?"
    word = words[0].rstrip(",;:")
    if "://" in word:
        word = word.split("://", 1)[1]
    return word.split("/", 1)[0] or "?"


# ---------------------------------------------------------------- ablation


def record_ablation(lesson: str, model: str, trials: int, with_: dict, without: dict,
                    negative_flips: list[str] | tuple = (), path: str | Path = ABLATION,
                    when: str | None = None) -> dict | None:
    """Append one per-lesson measurement: the eval cases scored with the lesson in force
    and without it, on one model, over `trials` runs. `with_` and `without` are
    {"passed": n, "counted": m}. `negative_flips` are the case ids that passed without
    the lesson and failed with it. Kept apart from the lessons file, which this never
    touches. None when the default file was not written (see `not_kept`)."""
    if not re.fullmatch(r"L-\d{3}", lesson or ""):
        raise ValueError(f"lesson must look like L-007, not '{lesson}'")
    if not model or not str(model).strip():
        raise ValueError("the model the trials ran on is required")
    if not isinstance(trials, int) or trials < 1:
        raise ValueError("trials must be a whole number of at least 1")
    for name, part in (("with", with_), ("without", without)):
        if not isinstance(part, dict) or set(part) != {"passed", "counted"}:
            raise ValueError(f"'{name}' must be {{'passed': n, 'counted': m}}")
        if not all(isinstance(part[k], int) and part[k] >= 0 for k in part) \
                or part["passed"] > part["counted"]:
            raise ValueError(f"'{name}': passed and counted are whole numbers, passed <= counted")
    if Path(path) == ABLATION and not_kept():
        return None
    entry = {"lesson": lesson, "model": str(model).strip(), "trials": trials,
             "with": dict(with_), "without": dict(without),
             "negative_flips": [str(case) for case in negative_flips],
             "recorded_at": when or now()}
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, sort_keys=True) + "\n")
    return entry


def read_ablation(path: str | Path = ABLATION) -> list[dict]:
    target = Path(path)
    if not target.is_file():
        return []
    entries = []
    for number, line in enumerate(target.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError as error:
            raise ValueError(f"{target}:{number}: not JSON ({error.msg})") from error
    return entries


def validated_on(lesson_id: str, ablation: list[dict]) -> list[str]:
    """One line per model the lesson was measured on (the newest record for each), or
    ["not measured"]."""
    newest: dict[str, dict] = {}
    for entry in ablation:
        if entry.get("lesson") == lesson_id:
            newest[str(entry.get("model"))] = entry       # the file is in time order
    if not newest:
        return ["not measured"]
    lines = []
    for model, entry in sorted(newest.items()):
        with_, without = entry.get("with") or {}, entry.get("without") or {}
        flips = entry.get("negative_flips") or []
        lines.append(f"{lesson_id} on {model}: {entry.get('trials')} trials, with "
                     f"{with_.get('passed')}/{with_.get('counted')}, without "
                     f"{without.get('passed')}/{without.get('counted')}, negative flips: "
                     f"{', '.join(map(str, flips)) if flips else 'none'}")
    return lines


# ---------------------------------------------------------------- lessons


APPROVE_COMMAND = 'uv run python -m scripts.learn approve {id} --approved-by "<your name>"'


def brief(skill: str, book: LessonBook) -> str:
    mine = [lesson for lesson in book.lessons if lesson.applies_to(skill)]
    in_force = [lesson for lesson in mine if lesson.in_force]
    waiting = [lesson for lesson in mine if lesson.status == "proposed"]
    unsigned = [lesson for lesson in mine if lesson.status == "approved" and not lesson.in_force]
    lines = [f"Lessons for {skill}: {len(in_force)} in force, {len(waiting)} waiting for the user."]
    if in_force:
        lines.append("\nIN FORCE. Apply each one in this run:")
        for lesson in in_force:
            lines.append(f"- {lesson.id} (approved): {lesson.rule}")
            lines.append(f"    seen: {lesson.observed}")
    if waiting:
        lines.append("\nNOT IN FORCE. These wait for the user's approval; do not act on them "
                     "until the user approves each one by name:")
        for lesson in waiting:
            lines.append(f"- {lesson.id} ({lesson.effect}): {lesson.rule}")
    if unsigned:
        lines.append("\nNOT IN FORCE. Marked approved in the lessons file, but not approved by a "
                     "named person; do not act on them, and tell the user:")
        for lesson in unsigned:
            lines.append(f"- {lesson.id}: {lesson.approval_problem}")
    if not mine:
        lines.append("None recorded yet.")
    lines.append("\nA lesson never relaxes a guardrail. If one seems to, follow the guardrail "
                 "and tell the user.")
    return "\n".join(lines)


def propose(book: LessonBook, **fields) -> Lesson:
    lesson = Lesson(id=book.next_id(), status="proposed", **fields)
    book.lessons.append(lesson)
    return lesson


def is_person(name: str) -> bool:
    """False for a name that describes the assistant or a tool rather than a person.
    The test is scripts.approver.not_a_person, shared with setup and pins."""
    from scripts.approver import not_a_person
    return not_a_person(name) is None


def set_status(book: LessonBook, lesson_id: str, status: str, by: str, today: datetime.date,
               reason: str | None = None) -> Lesson:
    if not by or not by.strip():
        raise ValueError("an approver name is required")
    if not is_person(by):
        raise ValueError(f"'{by.strip()}' cannot approve a lesson. A lesson is approved or "
                         "retired by a person, by name: show the user the command and let them run it.")
    for index, lesson in enumerate(book.lessons):
        if lesson.id == lesson_id:
            data = lesson.model_dump()
            data.update(status=status, approved_by=by.strip(), approved_on=today)
            if reason:
                data["note"] = reason
            book.lessons[index] = Lesson.model_validate(data)
            return book.lessons[index]
    raise ValueError(f"no lesson {lesson_id}")


# ---------------------------------------------------------------- eval history


def lessons_file(root: Path = ROOT) -> Path:
    """The lessons file the skills of the plugin at `root` read. For this plugin that is
    the state folder's copy when it has one (scripts/state.py), not the shipped file."""
    if Path(root).resolve() == ROOT:
        return state.shipped("references", "lessons.yaml")
    return Path(root) / "references" / "lessons.yaml"


def fingerprint(root: Path = ROOT) -> str:
    """One short hash of everything that decides how the skills behave."""
    digest = hashlib.sha256()
    patterns = ("skills/**/*.md", "agents/*.md", "commands/*.md", "references/*.md",
                "references/lessons.yaml", "scripts/*.py", "scripts/*.yaml", "schemas/*.py")
    for pattern in patterns:
        if pattern == "references/lessons.yaml":
            if lessons_file(root).is_file():
                digest.update(pattern.encode())
                digest.update(lessons_file(root).read_bytes())
            continue
        for path in sorted(root.glob(pattern)):
            digest.update(path.relative_to(root).as_posix().encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()[:12]


def history_entry(result: dict, root: Path = ROOT, book: LessonBook | None = None,
                  note: str | None = None, model: str | None = None,
                  cli_version: str | None = None) -> dict:
    """One line of score history. `root` is the plugin folder whose skills, scripts and
    lessons PRODUCED the run, which is not always the folder that scores it. `model` is
    the model the checkers ran on: the same skills on another model are another run."""
    book = book if book is not None else load_lessons(lessons_file(root))
    entry = _history_entry(result, root, book)
    entry["model"] = model
    entry["cli_version"] = cli_version
    if note:
        entry["note"] = note
    return entry


def _history_entry(result: dict, root: Path, book: LessonBook) -> dict:
    return {
        "recorded_at": now(),
        "run_date": result["run_date"],
        "fingerprint": fingerprint(root),
        "lessons_in_force": sum(lesson.in_force for lesson in book.lessons),
        "traps": {k: result["traps"][k] for k in ("passed", "counted", "blocked")},
        "overall": {k: result["overall"][k] for k in ("passed", "counted", "blocked")},
        "targets_met": result["targets_met"],
        "scoring_version": result.get("scoring_version"),
        "cases": {str(row["id"]): row["status"] for row in result["rows"]},
    }


def append_history(entry: dict, path: str | Path = HISTORY) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, sort_keys=True) + "\n")


def read_history(path: str | Path = HISTORY) -> list[dict]:
    target = Path(path)
    if not target.is_file():
        return []
    return [json.loads(line) for line in target.read_text(encoding="utf-8").splitlines()
            if line.strip()]


def trend(history: list[dict]) -> dict:
    """Compare the newest run with the one before it, case by case."""
    if not history:
        return {"runs": 0, "regressions": [], "fixed": [], "new_cases": [], "still_failing": []}
    last = history[-1]
    previous = history[-2] if len(history) > 1 else None
    out = {"runs": len(history), "last": last, "previous": previous, "regressions": [],
           "fixed": [], "new_cases": [], "still_failing": [], "newly_blocked": []}
    for case, status in sorted(last["cases"].items(), key=lambda item: int(item[0])):
        before = previous["cases"].get(case) if previous else None
        if before is None:
            if previous is not None:
                out["new_cases"].append(case)
            if status == "fail":
                out["still_failing"].append(case)
        elif before == "pass" and status == "fail":
            out["regressions"].append(case)
        elif before == "pass" and status == "blocked":
            out["newly_blocked"].append(case)
        elif before != "pass" and status == "pass":
            out["fixed"].append(case)
        elif status == "fail":
            out["still_failing"].append(case)
    return out


def _rate(part: dict) -> str:
    return f"{part['passed']} of {part['counted']}" + (
        f" ({part['blocked']} blocked)" if part["blocked"] else "")


def render_trend(result: dict) -> str:
    if not result["runs"]:
        return "No eval run is recorded yet. Score one with `scripts.eval_score ... --history`."
    last, previous = result["last"], result.get("previous")
    lines = [f"Eval runs recorded: {result['runs']}.",
             f"Newest ({last['run_date']}, version {last['fingerprint']}, "
             f"model {last.get('model') or 'not recorded'}): traps "
             f"{_rate(last['traps'])}, overall {_rate(last['overall'])}, targets "
             f"{'met' if last['targets_met'] else 'NOT met'}."]
    if previous:
        lines.append(f"Before ({previous['run_date']}, version {previous['fingerprint']}, "
                     f"model {previous.get('model') or 'not recorded'}): traps "
                     f"{_rate(previous['traps'])}, overall {_rate(previous['overall'])}.")
        if not (previous.get("model") and last.get("model")):
            lines.append("MODEL NOT RECORDED for one or both runs: a difference may come from a "
                         "change of model, not of the skills. Score with --model.")
        elif previous["model"] != last["model"]:
            lines.append(f"MODEL CHANGED between these runs ({previous['model']} → {last['model']}): "
                         "a difference may come from the model, not the skills. Compare runs on "
                         "the same model, and use scripts.eval_agree to see where models part.")
        if previous.get("scoring_version") != last.get("scoring_version"):
            lines.append(f"SCORING CHANGED between these runs ({previous.get('scoring_version') or 'unversioned'} "
                         f"→ {last.get('scoring_version') or 'unversioned'}; see evals/SCORING_CHANGES.md): "
                         "a case can pass or fail differently with the same verdict. Do not read the "
                         "difference as the effect of a skill change.")
        elif previous["fingerprint"] == last["fingerprint"] and previous.get("model") == last.get("model"):
            lines.append("Same version both times: any difference is run-to-run variation, "
                         "not the effect of a change.")
    for label, key in (("REGRESSIONS (passed before, fail now)", "regressions"),
                       ("Newly blocked", "newly_blocked"), ("Fixed", "fixed"),
                       ("Still failing", "still_failing"), ("New cases", "new_cases")):
        cases = result.get(key) or []
        lines.append(f"{label}: {', '.join(cases) if cases else 'none'}")
    if result["regressions"]:
        lines.append("A change that causes a regression is not kept: revert it or fix it, "
                     "then score again.")
    return "\n".join(lines)


# ---------------------------------------------------------------- calibration


def reports_note(given: str | None) -> str | None:
    """Why no outcomes can be read from the reports folder, or None when it is there.
    The default is `reports` under the working directory, which is the plugin folder
    when a skill runs and so is rarely where the user's reports are."""
    if given is None and not Path("reports").is_dir():
        return "no reports folder given; pass --reports <absolute path>"
    if given is not None and not Path(given).is_dir():
        return f"the reports folder {given} does not exist"
    return None


def load_outcomes(reports: str | Path | None = "reports") -> list:
    outcomes = []
    reports = "reports" if reports is None else reports
    for path in sorted(Path(reports).glob("*/outcomes.yaml")):
        data = yamlsafe.load(path.read_text(encoding="utf-8")) or {}
        outcomes += OutcomeLog.model_validate(data).outcomes
    return outcomes


def calibration(outcomes: list) -> dict:
    """How forecasts compared with what happened. Reported, never applied to a number."""
    groups: dict[str, list] = defaultdict(list)
    for outcome in outcomes:
        groups[outcome.metric].append(outcome)
    rows = []
    for metric, items in sorted(groups.items()):
        errors = [(o.actual - o.forecast_p50) / abs(o.forecast_p50)
                  for o in items if o.forecast_p50]
        with_p80 = [o for o in items if o.forecast_p80 is not None]
        # The P80 is the cautious figure: above the P50 for a cost or a date, below it
        # for a value such as NPV. An actual is inside when it is on the P50's side of it.
        over = [o.forecast_p80 < o.forecast_p50 for o in with_p80]
        inside = sum(o.actual >= o.forecast_p80 if value else o.actual <= o.forecast_p80
                     for o, value in zip(with_p80, over))
        rows.append({
            "metric": metric,
            "n": len(items),
            "mean_error": sum(errors) / len(errors) if errors else None,
            "mean_abs_error": sum(abs(e) for e in errors) / len(errors) if errors else None,
            "at_or_under_p50": sum(o.actual <= o.forecast_p50 for o in items),
            "p80_n": len(with_p80),
            "at_or_under_p80": inside,      # "within the P80", on whichever side it was forecast
            "p80_side": "over" if over and all(over) else "under" if not any(over) else "mixed",
            "enough": len(items) >= MIN_OUTCOMES,
        })
    return {"outcomes": len(outcomes), "rows": rows, "min_outcomes": MIN_OUTCOMES}


def render_calibration(result: dict) -> str:
    if not result["outcomes"] and result.get("note"):
        return (f"Track record: not measured: {result['note']} (the folder that holds "
                "<decision_id>/outcomes.yaml).")
    if not result["outcomes"]:
        return ("Track record: no actual outcomes are recorded yet, so forecast accuracy is "
                "unmeasured. Record actuals in reports/<decision_id>/outcomes.yaml.")
    lines = [f"Track record from {result['outcomes']} recorded outcome(s):"]
    for row in result["rows"]:
        text = f"- {row['metric']}: {row['n']} outcome(s)"
        if row["mean_error"] is not None:
            text += (f"; actual was on average {row['mean_error']:+.0%} against the P50 forecast "
                     f"(mean absolute error {row['mean_abs_error']:.0%})")
        if row["p80_n"]:
            side = {"under": "at or under", "over": "at or over", "mixed": "within"}[row["p80_side"]]
            text += f"; {row['at_or_under_p80']} of {row['p80_n']} came in {side} the P80"
        if not row["enough"]:
            text += (f". Fewer than {result['min_outcomes']} outcomes: too few to judge the "
                     "ranges")
        elif row["p80_n"] and row["at_or_under_p80"] / row["p80_n"] < 0.8 - 1e-9:
            text += (". Fewer than 80% landed within the P80, so the ranges have been too "
                     "narrow: ask the owners to widen them")
        lines.append(text + ".")
    lines.append("These figures describe past forecasts. They are never applied to a new "
                 "estimate automatically.")
    return "\n".join(lines)


# ---------------------------------------------------------------- review


def _guard_state(lesson: Lesson, history: list[dict], root: Path) -> str:
    guard = lesson.guard
    if guard.kind == "none":
        return "NO GUARD: nothing would catch this if it came back"
    if guard.kind == "eval-case":
        if not history:
            return f"eval case {guard.ref}: no run recorded"
        status = history[-1]["cases"].get(str(guard.ref))
        return f"eval case {guard.ref}: {status or 'not in the newest run'}"
    if guard.kind == "test":
        file_name, _, test_name = str(guard.ref).partition("::")
        path = root / file_name
        if not path.is_file():
            return f"test {guard.ref}: FILE MISSING"
        if test_name and f"def {test_name}(" not in path.read_text(encoding="utf-8"):
            return f"test {guard.ref}: TEST MISSING"
        return f"test {guard.ref}: present"
    return f"self-check '{guard.ref}'"


def _group_attribution(members: list[dict], log_models: set) -> str:
    kinds = [attribute_event(event) for event in members]
    if "instrumentation" in kinds:
        return "instrumentation"
    if all(kind == "environment" for kind in kinds):
        return "environment"
    models = {event.get("model_id") for event in members}
    if len(log_models) >= 2 and None not in models and models < log_models:
        return "model_change"
    return "spec" if "spec" in kinds else "agent"


def _groups(events: list[dict]) -> list[dict]:
    """Failed events grouped by (skill, check), and a fetch problem also by (host, cause),
    most runs first. Each row keeps its events under "members"."""
    groups: dict[tuple, dict] = {}
    for event in events:
        is_fetch = event.get("check") == "fetch"
        host = fetch_host(event) if is_fetch else None
        cause = event.get("cause") if is_fetch else None
        key = (event.get("skill", "?"), event.get("check", "?"), host, cause)
        group = groups.setdefault(key, {"skill": key[0], "check": key[1], "host": host,
                                        "cause": cause, "times": 0, "runs": set(),
                                        "last": "", "detail": "", "corrected": 0,
                                        "members": []})
        group["times"] += int(event.get("count", 1))
        group["runs"].add(event.get("run") or event.get("ts", ""))
        group["corrected"] += event.get("result") == "corrected"
        group["members"].append(event)
        if event.get("ts", "") >= group["last"]:
            group["last"], group["detail"] = event.get("ts", ""), event.get("detail", "")
    rows = []
    for group in sorted(groups.values(), key=lambda g: (-len(g["runs"]), g["skill"], g["check"],
                                                        g["host"] or "", g["cause"] or "")):
        members = group["members"]
        rows.append({**group, "runs": len(group["runs"]),
                     "run_kinds": sorted({e.get("run_kind", "unknown") for e in members}),
                     "models": sorted({str(e["model_id"]) for e in members if e.get("model_id")})})
    return rows


def review(events: list[dict], book: LessonBook, history: list[dict], outcomes: list,
           root: Path = ROOT, *, include_eval: bool = False,
           ablation: list[dict] | None = None) -> dict:
    """What the log says should change. Only production events (and eval events with
    `include_eval`) count towards a candidate; the rest are set aside and counted by kind.
    Fetch problems are grouped by (host, cause), and each group is attributed: only
    agent and spec groups are candidate lessons."""
    events = [with_provenance(event) for event in events]
    counted_kinds = ("production", "eval") if include_eval else ("production",)
    kinds = Counter(event["run_kind"] for event in events)
    counted = [event for event in events if event["run_kind"] in counted_kinds]
    set_aside = {kind: n for kind, n in sorted(kinds.items()) if kind not in counted_kinds}
    log_models = {event.get("model_id") for event in counted if event.get("model_id")}

    answered = {check for lesson in book.lessons if lesson.status != "retired"
                for check in lesson.checks}
    answered |= {lesson.guard.ref for lesson in book.lessons
                 if lesson.status != "retired" and lesson.guard.kind == "selfcheck"}
    failed = [event for event in events if event.get("result") != "pass"]
    # A script of ours failing is a bug whatever kind of run found it, and once is enough:
    # bug tickets are drawn from every event, not only the counted ones.
    bug_tickets = [{**row, "attribution": "instrumentation"} for row in
                   _groups([e for e in failed if attribute_event(e) == "instrumentation"])]
    candidates, known, availability, model_specific = [], [], [], []
    for row in _groups([e for e in failed if e["run_kind"] in counted_kinds
                        and attribute_event(e) != "instrumentation"]):
        members = row.pop("members")
        row["attribution"] = _group_attribution(members, log_models)
        recurs = row["check"].startswith("correction") or row["runs"] >= REPEAT_THRESHOLD
        if row["attribution"] == "environment":
            availability.append(row)
        elif row["check"] in answered:
            known.append(row)
        elif not recurs:
            known.append({**row, "once": True})
        elif row["attribution"] == "model_change":
            model_specific.append(row)
        else:
            candidates.append(row)
    for row in bug_tickets:
        row.pop("members")

    fetches: dict[str, int] = defaultdict(int)
    rechecks = {"total": 0, "disagreed": 0}
    for event in counted:
        if event.get("check") == "fetch" and event.get("result") == "fail" \
                and attribute_event(event) == "environment" \
                and event.get("cause") != "network-disabled":
            fetches[fetch_host(event)] += int(event.get("count", 1))
        if event.get("check") == "recheck":
            rechecks["total"] += int(event.get("count", 1))
            rechecks["disagreed"] += int(event.get("count", 1)) * (event.get("result") == "fail")

    ablation = ablation or []
    lessons = [{"id": lesson.id, "status": lesson.status, "effect": lesson.effect,
                "skills": lesson.skills, "rule": lesson.rule,
                "guard": _guard_state(lesson, history, root),
                "in_skill_text": lesson.in_skill_text,
                "validated_on": validated_on(lesson.id, ablation)}
               for lesson in book.lessons if lesson.status != "retired"]
    return {
        "events": len(events),
        "counted_events": len(counted),
        "counted_kinds": list(counted_kinds),
        "include_eval": include_eval,
        "run_kinds": dict(sorted(kinds.items())),
        "set_aside": set_aside,
        "inferred": {"run_kind": sum(bool(e.get("run_kind_inferred")) for e in events),
                     "cause": sum(bool(e.get("cause_inferred")) for e in events)},
        "candidates": candidates,
        "known": known,
        "bug_tickets": bug_tickets,
        "source_availability": availability,
        "model_specific": model_specific,
        "unreliable_sources": {host: n for host, n in sorted(fetches.items())
                               if n >= FETCH_FAILURE_THRESHOLD},
        "rechecks": rechecks,
        "lessons": lessons,
        "waiting_for_user": [l["id"] for l in lessons if l["status"] == "proposed"],
        "approval_problems": [lesson.id for lesson in book.lessons if lesson.approval_problem],
        "unguarded": [l["id"] for l in lessons if l["guard"].startswith("NO GUARD")],
        "broken_guards": [l["id"] for l in lessons
                          if "MISSING" in l["guard"] or l["guard"].endswith(": fail")],
        "trend": trend(history),
        "calibration": calibration(outcomes),
    }


def _problem(row: dict) -> str:
    if row.get("host") is None:
        return row["check"]
    return f"{row['check']} ({row['host']}, {row.get('cause') or 'cause unclear'})"


def _group_table(rows: list[dict], with_attribution: bool = False,
                 with_kinds: bool = False) -> list[str]:
    head = "| Skill | Problem |" + (" Attribution |" if with_attribution else "") \
        + (" Run kinds |" if with_kinds else "") + " Times | Runs | Last seen | Latest detail |"
    lines = [head, "|" + " --- |" * (head.count("|") - 1)]
    for row in rows:
        lines.append(f"| {row['skill']} | {_problem(row)} |"
                     + (f" {row['attribution']} |" if with_attribution else "")
                     + (f" {', '.join(row.get('run_kinds') or [])} |" if with_kinds else "")
                     + f" {row['times']} | {row['runs']} | {row['last'][:10]} | "
                     f"{str(row['detail'])[:160].replace('|', '/')} |")
    return lines


def render_review(result: dict, today: datetime.date) -> str:
    counted_kinds = result.get("counted_kinds", ["production"])
    set_aside = result.get("set_aside", {})
    aside = ", ".join(f"{kind} {n}" for kind, n in set_aside.items()) or "none"
    lines = [f"# Learning review, {today.isoformat()}", "",
             f"Events in the log: {result['events']}. Nothing below has been applied. "
             "Lessons, answer keys and skill text change only when the user approves.", "",
             f"Counted towards candidate lessons: {result.get('counted_events', result['events'])} "
             f"({' and '.join(counted_kinds)} runs). Set aside: {aside}."
             + ("" if result.get("include_eval") else
                " Eval events count only with --include-eval.")
             + " Events from tests, benches, synthetic runs, or of unknown origin, are never "
               "counted.", ""]
    inferred = result.get("inferred") or {}
    if inferred.get("run_kind") or inferred.get("cause"):
        lines += [f"Logged before provenance was recorded, so inferred from the run path and "
                  f"detail: run kind of {inferred.get('run_kind', 0)} event(s), fetch cause of "
                  f"{inferred.get('cause', 0)}.", ""]
    lines += ["## Measured performance", "", render_trend(result["trend"]), "",
              render_calibration(result["calibration"]), ""]
    rechecks = result["rechecks"]
    if rechecks["total"]:
        lines += [f"Independent re-checks: {rechecks['disagreed']} of {rechecks['total']} "
                  "disagreed with the first check.", ""]
    lines += ["## Candidate lessons", ""]
    if result["candidates"]:
        lines.append("Each of these recurred, or is a correction from the user, no lesson "
                     "answers it yet, and it was attributed to the agent or the spec (not to "
                     "a site, a script of ours or a change of model). Find the cause, then "
                     "record a lesson with `scripts.learn propose`.")
        lines += [""] + _group_table(result["candidates"], with_attribution=True)
    else:
        lines.append("None.")
    lines += ["", "## Bug tickets, not lessons", ""]
    if result.get("bug_tickets"):
        lines.append("A script of this plugin failed or mis-read a page. Fix the script; a "
                     "lesson would only teach the skill to work around it. Listed from every "
                     "run, whatever its kind, and the first time it is seen.")
        lines += [""] + _group_table(result["bug_tickets"], with_kinds=True)
    else:
        lines.append("None.")
    lines += ["", "## Source availability, not lessons", ""]
    if result.get("source_availability"):
        lines.append("The site refused, timed out, was not found or was empty, or the run was "
                     "offline on purpose. Nothing the skill does differently would change it.")
        lines += [""] + _group_table(result["source_availability"])
    else:
        lines.append("None.")
    if result["unreliable_sources"]:
        lines += [""] + [f"- {host}: {n} failed fetches. Check the registry entry's `access` "
                         "value (a change goes to the user as a proposed patch)."
                         for host, n in result["unreliable_sources"].items()]
    if result.get("model_specific"):
        lines += ["", "## Seen on some models only, not lessons yet", "",
                  "These recurred only on the models named. Compare the same case across "
                  "models (scripts.eval_agree) before calling it a lesson.", ""]
        lines += _group_table(result["model_specific"])
        for row in result["model_specific"]:
            lines.append(f"- {row['skill']} / {_problem(row)}: {', '.join(row['models'])}")
    lines += ["", "## Lessons on file", ""]
    if result["lessons"]:
        lines += ["| Id | Status | Effect | Skills | Guard | In skill text |",
                  "| --- | --- | --- | --- | --- | --- |"]
        for lesson in result["lessons"]:
            lines.append(f"| {lesson['id']} | {lesson['status']} | {lesson['effect']} | "
                         f"{', '.join(lesson['skills'])} | {lesson['guard']} | "
                         f"{'yes' if lesson['in_skill_text'] else 'no'} |")
        lines += ["", "### Measured effect of each lesson (eval runs with and without it)", ""]
        for lesson in result["lessons"]:
            for line in lesson.get("validated_on") or ["not measured"]:
                lines.append(f"- {lesson['id']}: not measured" if line == "not measured"
                             else f"- {line}")
    else:
        lines.append("None.")
    lines += ["", "## For the user", ""]
    asks = []
    if result["waiting_for_user"]:
        asks.append("Approve or retire: " + ", ".join(result["waiting_for_user"]) + ".")
    if result.get("approval_problems"):
        asks.append("Not approved by a named person, so not in force (approve again by name, or "
                    "retire): " + ", ".join(result["approval_problems"]) + ".")
    if result["unguarded"]:
        asks.append("No guard yet (add an eval case or a test): "
                    + ", ".join(result["unguarded"]) + ".")
    if result["broken_guards"]:
        asks.append("Guard failing or missing: " + ", ".join(result["broken_guards"]) + ".")
    if result["trend"].get("regressions"):
        asks.append("Eval regressions: cases " + ", ".join(result["trend"]["regressions"]) + ".")
    lines += [f"{n}. {ask}" for n, ask in enumerate(asks, 1)] or ["Nothing waiting."]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- CLI


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="The learning loop.")
    parser.add_argument("--lessons", default=str(DEFAULT_LESSONS))
    parser.add_argument("--events", default=str(EVENTS))
    parser.add_argument("--history", default=str(HISTORY))
    parser.add_argument("--ablation", default=str(ABLATION))
    sub =parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("brief")
    p.add_argument("skill", choices=SKILLS)

    p = sub.add_parser("log")
    p.add_argument("--skill", required=True, choices=SKILLS)
    p.add_argument("--check", required=True)
    p.add_argument("--result", required=True, choices=RESULTS)
    p.add_argument("--detail", default="")
    p.add_argument("--run", default="")
    p.add_argument("--cause", default=None, choices=CAUSES,
                   help="for a fetch problem: what kind of failure it was")
    p.add_argument("--run-kind", default=None, choices=RUN_KINDS,
                   help="default: env DA_RUN_KIND, else production")
    p.add_argument("--model", default=None, help="model id (default: env DA_MODEL)")
    p.add_argument("--cli-version", default=None,
                   help="Claude Code version (default: env DA_CLI_VERSION)")
    p.add_argument("--case-id", default=None, help="eval case id (default: env DA_CASE_ID)")

    p = sub.add_parser("correct")
    p.add_argument("--skill", required=True, choices=SKILLS)
    p.add_argument("--ref", required=True, help="claim id, cost line, option or item")
    p.add_argument("--was", required=True)
    p.add_argument("--should-be", required=True)
    p.add_argument("--because", required=True)
    p.add_argument("--confirmed-by", required=True)
    p.add_argument("--run", default="")

    p = sub.add_parser("propose")
    p.add_argument("--skill", required=True, action="append",
                   choices=SKILLS + ("all",))
    for name in ("observed", "evidence", "cause", "rule"):
        p.add_argument(f"--{name}", required=True)
    p.add_argument("--effect", required=True, choices=("tighten", "change"))
    p.add_argument("--guard-kind", default="none",
                   choices=("eval-case", "test", "selfcheck", "none"))
    p.add_argument("--guard-ref", default=None)
    p.add_argument("--check", action="append", default=[])

    for name in ("approve", "retire"):
        p = sub.add_parser(name)
        p.add_argument("lesson_id")
        p.add_argument("--approved-by", required=True)
        p.add_argument("--reason", default=None)

    p = sub.add_parser("review")
    p.add_argument("--reports", default=None,
                   help="the folder that holds <decision_id>/outcomes.yaml (default: ./reports)")
    p.add_argument("--out", default=None)
    p.add_argument("--json", action="store_true")
    p.add_argument("--include-eval", action="store_true",
                   help="count eval-run events towards candidate lessons (default: production only)")

    sub.add_parser("trend")

    p = sub.add_parser("calibration")
    p.add_argument("--reports", default=None,
                   help="the folder that holds <decision_id>/outcomes.yaml (default: ./reports)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    today = datetime.date.today()
    try:
        if args.command == "brief":
            print(brief(args.skill, load_lessons(args.lessons)))
        elif args.command == "log":
            if log_event(args.skill, args.check, args.result, args.detail, args.run, args.events,
                         cause=args.cause, run_kind=args.run_kind, model_id=args.model,
                         cli_version=args.cli_version, case_id=args.case_id):
                print(f"logged {args.skill} / {args.check} / {args.result}")
        elif args.command == "correct":
            from scripts.approver import not_a_person
            why = not_a_person(args.confirmed_by)
            if why:
                raise ValueError(f"a correction is confirmed by a person, by name: {why}. Ask the "
                                 "user for their name and give it with --confirmed-by.")
            detail = (f"{args.ref}: was '{args.was}', should be '{args.should_be}', because "
                      f"{args.because} (confirmed by {args.confirmed_by})")
            kept = log_event(args.skill, f"correction:{args.ref}", "corrected", detail, args.run,
                             args.events)
            print((f"logged the correction for {args.ref}." if kept
                   else f"the correction for {args.ref} was NOT logged.")
                  + "\nNow: (1) find why the skill got "
                  "it wrong; (2) record it with `scripts.learn propose`; (3) draft an eval "
                  "case that would have caught it and give it to the user with the answer and its "
                  "source. Do not add it to evals/cases.yaml yourself.\nA lesson recorded from "
                  "this does not apply until the user approves it by name:\n    "
                  + APPROVE_COMMAND.format(id="<id>"))
        elif args.command == "propose":
            book = load_lessons(args.lessons)
            lesson = propose(
                book, recorded_on=today, skills=args.skill, observed=args.observed,
                evidence=args.evidence, cause=args.cause, rule=args.rule, effect=args.effect,
                guard=Guard(kind=args.guard_kind, ref=args.guard_ref), checks=args.check)
            save_lessons(book, args.lessons)
            print(f"recorded {lesson.id} (proposed, {lesson.effect}). It is NOT in force: it does "
                  "not apply until the user approves it by name:\n    "
                  + APPROVE_COMMAND.format(id=lesson.id))
        elif args.command in ("approve", "retire"):
            from scripts import approver
            book = load_lessons(args.lessons)
            status = "approved" if args.command == "approve" else "retired"
            # Refuse a bad name or an unknown lesson before asking anyone to confirm.
            set_status(book.model_copy(deep=True), args.lesson_id, status, args.approved_by,
                       today, args.reason)
            # A person at a terminal types the phrase; nothing is written otherwise.
            approver.confirm_by_person(args.command, args.lesson_id)
            lesson = set_status(book, args.lesson_id, status, args.approved_by, today,
                                args.reason)
            save_lessons(book, args.lessons)
            print(f"{lesson.id} is now {lesson.status} (by {lesson.approved_by}, "
                  f"{lesson.approved_on}).")
        elif args.command == "review":
            result = review(read_events(args.events), load_lessons(args.lessons),
                            read_history(args.history), load_outcomes(args.reports),
                            include_eval=args.include_eval,
                            ablation=read_ablation(args.ablation))
            if reports_note(args.reports):
                result["calibration"]["note"] = reports_note(args.reports)
            if args.json:
                print(json.dumps(result, indent=2, default=str))
            else:
                text = render_review(result, today)
                if not args.out and not_kept():
                    print(text)                   # shown, not saved inside an installed copy
                else:
                    target = Path(args.out) if args.out else REVIEW_DIR / f"review-{today}.md"
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(text, encoding="utf-8")
                    print(text + f"\nwrote {target}")
        elif args.command == "trend":
            result = trend(read_history(args.history))
            print(render_trend(result))
            return 3 if result["regressions"] else 0
        elif args.command == "calibration":
            result = calibration(load_outcomes(args.reports))
            if reports_note(args.reports):
                result["note"] = reports_note(args.reports)
            print(render_calibration(result))
    except (OSError, ValueError, ValidationError, yaml.YAMLError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
