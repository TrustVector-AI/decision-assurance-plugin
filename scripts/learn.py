"""The learning loop: lessons, an event log, eval history, forecast calibration.

    uv run python -m scripts.learn brief <skill>          lessons a skill reads before it starts
    uv run python -m scripts.learn log --skill S --check C --result fail --detail "..."
    uv run python -m scripts.learn correct --skill S --ref E7 --was X --should-be Y \
        --because "..." --confirmed-by "<your name>"            the user corrected a result
    uv run python -m scripts.learn propose --skill S --observed ... --evidence ... \
        --cause ... --rule ... --effect tighten|change [--guard-kind K --guard-ref R]
    uv run python -m scripts.learn approve L-003 --approved-by "<your name>"
    uv run python -m scripts.learn retire L-003 --approved-by "<your name>" --reason "..."
    uv run python -m scripts.learn review                  what the log says should change
    uv run python -m scripts.learn trend                   last eval run against the one before
    uv run python -m scripts.learn calibration             forecasts against recorded actuals

Nothing here edits a skill, an answer key, the registry or a pin. It records, measures
and proposes. A lesson of either effect applies only once a named person has approved it:
`--approved-by` and `--confirmed-by` take that person's name, and a placeholder, the
default "the user" or the name of an assistant or a tool is refused. No network access.

Exit codes: 0 ok, 1 error, 3 `trend` found a case that used to pass and now fails.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import sys
from collections import defaultdict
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
REVIEW_DIR = state.learning_dir()
RESULTS = ("pass", "fail", "corrected")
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
) -> dict | None:
    """Append one event to the log and return it; None when it was not written (the
    default log of an installed copy with no state folder: see `not_kept`)."""
    if result not in RESULTS:
        raise ValueError(f"result must be one of {', '.join(RESULTS)}")
    if Path(path) == EVENTS and not_kept():
        return None
    event = {"ts": when or now(), "skill": skill, "check": check, "result": result,
             "count": count, "run": run, "detail": detail}
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(event, ensure_ascii=False) + "\n")
    return event


def read_events(path: str | Path = EVENTS) -> list[dict]:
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
    return events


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
                  note: str | None = None) -> dict:
    """One line of score history. `root` is the plugin folder whose skills, scripts and
    lessons PRODUCED the run, which is not always the folder that scores it."""
    book = book if book is not None else load_lessons(lessons_file(root))
    entry = _history_entry(result, root, book)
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
             f"Newest ({last['run_date']}, version {last['fingerprint']}): traps "
             f"{_rate(last['traps'])}, overall {_rate(last['overall'])}, targets "
             f"{'met' if last['targets_met'] else 'NOT met'}."]
    if previous:
        lines.append(f"Before ({previous['run_date']}, version {previous['fingerprint']}): traps "
                     f"{_rate(previous['traps'])}, overall {_rate(previous['overall'])}.")
        if previous.get("scoring_version") != last.get("scoring_version"):
            lines.append(f"SCORING CHANGED between these runs ({previous.get('scoring_version') or 'unversioned'} "
                         f"→ {last.get('scoring_version') or 'unversioned'}; see evals/SCORING_CHANGES.md): "
                         "a case can pass or fail differently with the same verdict. Do not read the "
                         "difference as the effect of a skill change.")
        elif previous["fingerprint"] == last["fingerprint"]:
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


def review(events: list[dict], book: LessonBook, history: list[dict], outcomes: list,
           root: Path = ROOT) -> dict:
    answered = {check for lesson in book.lessons if lesson.status != "retired"
                for check in lesson.checks}
    answered |= {lesson.guard.ref for lesson in book.lessons
                 if lesson.status != "retired" and lesson.guard.kind == "selfcheck"}
    groups: dict[tuple, dict] = {}
    for event in events:
        if event.get("result") == "pass":
            continue
        key = (event.get("skill", "?"), event.get("check", "?"))
        group = groups.setdefault(key, {"skill": key[0], "check": key[1], "times": 0,
                                        "runs": set(), "last": "", "detail": "",
                                        "corrected": 0})
        group["times"] += int(event.get("count", 1))
        group["runs"].add(event.get("run") or event.get("ts", ""))
        group["corrected"] += event.get("result") == "corrected"
        if event.get("ts", "") >= group["last"]:
            group["last"], group["detail"] = event.get("ts", ""), event.get("detail", "")
    candidates, known = [], []
    for group in sorted(groups.values(), key=lambda g: (-len(g["runs"]), g["skill"], g["check"])):
        row = {**group, "runs": len(group["runs"])}
        is_correction = group["check"].startswith("correction")
        if group["check"] in answered:
            known.append(row)
        elif is_correction or row["runs"] >= REPEAT_THRESHOLD:
            candidates.append(row)
        else:
            known.append({**row, "once": True})

    fetches: dict[str, int] = defaultdict(int)
    rechecks = {"total": 0, "disagreed": 0}
    for event in events:
        if event.get("check") == "fetch" and event.get("result") == "fail":
            words = str(event.get("detail") or "").split()      # the logger writes "" when no detail is given
            fetches[words[0] if words else "?"] += int(event.get("count", 1))
        if event.get("check") == "recheck":
            rechecks["total"] += int(event.get("count", 1))
            rechecks["disagreed"] += int(event.get("count", 1)) * (event.get("result") == "fail")

    lessons = [{"id": lesson.id, "status": lesson.status, "effect": lesson.effect,
                "skills": lesson.skills, "rule": lesson.rule,
                "guard": _guard_state(lesson, history, root),
                "in_skill_text": lesson.in_skill_text}
               for lesson in book.lessons if lesson.status != "retired"]
    return {
        "events": len(events),
        "candidates": candidates,
        "known": known,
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


def render_review(result: dict, today: datetime.date) -> str:
    lines = [f"# Learning review, {today.isoformat()}", "",
             f"Events in the log: {result['events']}. Nothing below has been applied. "
             "Lessons, answer keys and skill text change only when the user approves.", "",
             "## Measured performance", "", render_trend(result["trend"]), "",
             render_calibration(result["calibration"]), ""]
    rechecks = result["rechecks"]
    if rechecks["total"]:
        lines += [f"Independent re-checks: {rechecks['disagreed']} of {rechecks['total']} "
                  "disagreed with the first check.", ""]
    lines += ["## Candidate lessons", ""]
    if result["candidates"]:
        lines.append("Each of these recurred, or is a correction from the user, and no lesson "
                     "answers it yet. Find the cause, then record a lesson with "
                     "`scripts.learn propose`.")
        lines += ["", "| Skill | Problem | Times | Runs | Last seen | Latest detail |",
                  "| --- | --- | --- | --- | --- | --- |"]
        for row in result["candidates"]:
            lines.append(f"| {row['skill']} | {row['check']} | {row['times']} | {row['runs']} | "
                         f"{row['last'][:10]} | {str(row['detail'])[:160].replace('|', '/')} |")
    else:
        lines.append("None.")
    lines += ["", "## Sources that keep failing to load", ""]
    if result["unreliable_sources"]:
        lines += [f"- {host}: {n} failed fetches. Check the registry entry's `access` value "
                  "(a change goes to the user as a proposed patch)."
                  for host, n in result["unreliable_sources"].items()]
    else:
        lines.append("None.")
    lines += ["", "## Lessons on file", ""]
    if result["lessons"]:
        lines += ["| Id | Status | Effect | Skills | Guard | In skill text |",
                  "| --- | --- | --- | --- | --- | --- |"]
        for lesson in result["lessons"]:
            lines.append(f"| {lesson['id']} | {lesson['status']} | {lesson['effect']} | "
                         f"{', '.join(lesson['skills'])} | {lesson['guard']} | "
                         f"{'yes' if lesson['in_skill_text'] else 'no'} |")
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
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("brief")
    p.add_argument("skill", choices=SKILLS)

    p = sub.add_parser("log")
    p.add_argument("--skill", required=True, choices=SKILLS)
    p.add_argument("--check", required=True)
    p.add_argument("--result", required=True, choices=RESULTS)
    p.add_argument("--detail", default="")
    p.add_argument("--run", default="")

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
            if log_event(args.skill, args.check, args.result, args.detail, args.run, args.events):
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
            book = load_lessons(args.lessons)
            status = "approved" if args.command == "approve" else "retired"
            lesson = set_status(book, args.lesson_id, status, args.approved_by, today,
                                args.reason)
            save_lessons(book, args.lessons)
            print(f"{lesson.id} is now {lesson.status} (by {lesson.approved_by}, "
                  f"{lesson.approved_on}).")
        elif args.command == "review":
            result = review(read_events(args.events), load_lessons(args.lessons),
                            read_history(args.history), load_outcomes(args.reports))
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
