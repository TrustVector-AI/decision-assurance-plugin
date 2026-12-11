"""Score a run of k trials per case, and compare runs (models, lessons) fairly.

    uv run python -m scripts.eval_trials reports/evals/<run> [--out evals/results/<run>.md]
    uv run python -m scripts.eval_trials matrix reports/evals/<run-a> reports/evals/<run-b> ... \
        [--out evals/results/<name>.md]
    uv run python -m scripts.eval_trials ablation reports/evals/<baseline> reports/evals/<ablated>

A run folder from scripts.eval_run holds trial-1/, trial-2/, ... Each trial is scored by
scripts.eval_score exactly as a single run is. Then, per case:

  stable pass   every scored trial passed            stable fail   every scored trial failed
  flaky         some passed, some failed             blocked       the source was unreachable
  incomplete    fewer scored trials than were run (infra errors or contaminated trials)

Each trial of a case has one outcome: pass, fail, blocked-source (an Unverifiable
verdict with a recorded failed fetch), infra-error (the process failed and wrote nothing
valid: a limit, a crash, a permission prompt) or contaminated (it tried to reach the
answer key). Only pass and fail are scored. A run whose unscored share passes
--max-unscored (default 0.10) is marked INCOMPLETE.

Figures, all at 95%:
  pass@1   passes / scored case-trials, with a Wilson interval (it stays honest at 23/23,
           where a normal-approximation interval collapses to zero width)
  pass^k   the share of cases that passed every trial: what "right every time" means
  traps    met only when every trap passes every trial

Two runs on the same cases are compared case by case (each case stable pass or not)
with an exact McNemar test: with 24 cases, at least six one-way flips are needed to see
a change, so one or two flips are reported as "no detectable difference".

`matrix` puts several runs side by side (one column per model, from each run's run.json)
and reports each model's figures and every pair's McNemar test. Claim "no detectable
difference at this suite size", never "model-independent". `ablation` compares a run
with lessons left out (`eval_run --ablate`) against a baseline on the same model and
records the result in the state folder's evals/ablation.jsonl. No network.

Exit code: 0 targets met; 2 not met or incomplete; 1 error.
"""

from __future__ import annotations

import argparse
import datetime
import json
import math
import sys
from pathlib import Path

from schemas.registry import DEFAULT_REGISTRY, load_registry
from scripts import eval_score

SCORED = ("pass", "fail")
AGENT_KINDS = ("fact-check", "fail-closed", "leveraged-service", "watch-classify")
Z = 1.959963984540054
MAX_UNSCORED = 0.10


def wilson(passed: int, total: int, z: float = Z) -> tuple[float, float]:
    """The Wilson score interval for passed/total."""
    if total == 0:
        return 0.0, 1.0
    p = passed / total
    denom = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denom
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact McNemar p-value for b and c one-way flips."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def trials_of(run: Path) -> list[Path]:
    found = sorted((p for p in run.glob("trial-*") if p.is_dir()),
                   key=lambda p: int(p.name.split("-")[1]) if p.name.split("-")[1].isdigit() else 0)
    if not found:
        raise ValueError(f"{run} has no trial-<n> folders (is it a scripts.eval_run run?)")
    return found


def outcome_of(row: dict, outcomes: dict) -> str:
    recorded = (outcomes.get(str(row["id"])) or {}).get("outcome")
    if recorded in ("infra-error", "contaminated"):
        return recorded
    if row["status"] == "blocked":
        return "blocked-source"
    if row["status"] == "pass":
        return "pass"
    return "fail"


def score_run(run: Path, run_date: datetime.date | None = None, registry=None,
              cases_path: str | Path = eval_score.CASES_PATH,
              max_unscored: float = MAX_UNSCORED) -> dict:
    run = Path(run)
    info = eval_score.run_info(run)
    if run_date is None:
        run_date = datetime.date.fromisoformat(info["run_date"]) if info.get("run_date") \
            else datetime.date.today()
    registry = registry if registry is not None else load_registry(DEFAULT_REGISTRY)
    per_case: dict[str, dict] = {}
    trial_results = []
    for folder in trials_of(run):
        result = eval_score.score(folder, run_date, cases_path, registry)
        outcomes_path = folder / "outcomes.json"
        outcomes = json.loads(outcomes_path.read_text()) if outcomes_path.is_file() else {}
        trial_results.append({"trial": folder.name, "scoring_version": result["scoring_version"],
                              "key_hash": result["key_hash"]})
        chosen = info.get("cases")
        for row in result["rows"]:
            if chosen is not None and row["kind"] in AGENT_KINDS and row["id"] not in chosen:
                continue            # an agent-run case this run did not include (--only)
            case = per_case.setdefault(str(row["id"]), {
                "id": row["id"], "kind": row["kind"], "trap": row["trap"], "input": row["input"],
                "expected": row["expected"], "outcomes": [], "got": [], "detail": []})
            outcome = outcome_of(row, outcomes)
            case["outcomes"].append(outcome)
            case["got"].append(row["got"])
            if outcome in ("fail", "infra-error", "contaminated"):
                why = (outcomes.get(str(row["id"])) or {}).get("why") or row.get("detail") or []
                case["detail"].append(f"{folder.name}: " + "; ".join(str(w) for w in why)[:400])
    k = len(trial_results)
    for case in per_case.values():
        scored = [o for o in case["outcomes"] if o in SCORED]
        case["passed"] = scored.count("pass")
        case["scored"] = len(scored)
        if case["outcomes"] and all(o == "blocked-source" for o in case["outcomes"]):
            case["class"] = "blocked"
        elif case["scored"] < k - case["outcomes"].count("blocked-source") or not scored:
            case["class"] = "incomplete"
        elif case["passed"] == case["scored"]:
            case["class"] = "stable pass"
        elif case["passed"] == 0:
            case["class"] = "stable fail"
        else:
            case["class"] = "flaky"
    targets = eval_score.load_cases(cases_path).get("targets", {"overall": 0.9})
    return summarise(run, info, per_case, trial_results, k, targets, max_unscored)


def summarise(run: Path, info: dict, per_case: dict, trial_results: list, k: int,
              targets: dict, max_unscored: float = MAX_UNSCORED) -> dict:
    cases = sorted(per_case.values(), key=lambda c: c["id"])
    passed = sum(c["passed"] for c in cases)
    scored = sum(c["scored"] for c in cases)
    every = [o for c in cases for o in c["outcomes"]]
    unscored = sum(o in ("infra-error", "contaminated") for o in every)
    full = [c for c in cases if c["class"] in ("stable pass", "stable fail", "flaky")]
    traps = [c for c in cases if c["trap"]]
    trap_ok = all(c["class"] == "stable pass" for c in traps)
    low, high = wilson(passed, scored)
    versions = sorted({t["scoring_version"] for t in trial_results})
    keys = sorted({t["key_hash"] for t in trial_results})
    unscored_share = unscored / len(every) if every else 0.0
    return {
        "run": str(run), "model": info.get("model"), "trials": k,
        "scoring_version": versions[0] if len(versions) == 1 else versions,
        "key_hash": keys[0] if len(keys) == 1 else keys,
        "key_hash_before_run": info.get("key_hash"),
        "key_unchanged_since_start": info.get("key_hash") in (None, *keys) and len(keys) == 1,
        "ablated": info.get("ablated") or [],
        "cases": cases,
        "pass_at_1": {"passed": passed, "scored": scored,
                      "rate": passed / scored if scored else 0.0, "wilson95": [low, high]},
        "pass_hat_k": {"cases": sum(c["class"] == "stable pass" for c in full), "of": len(full),
                       "rate": (sum(c["class"] == "stable pass" for c in full) / len(full)) if full else 0.0},
        "traps": {"every_trial_passed": trap_ok,
                  "stable": sum(c["class"] == "stable pass" for c in traps), "of": len(traps)},
        "flaky": [c["id"] for c in cases if c["class"] == "flaky"],
        "stable_fail": [c["id"] for c in cases if c["class"] == "stable fail"],
        "blocked": [c["id"] for c in cases if c["class"] == "blocked"],
        "incomplete_cases": [c["id"] for c in cases if c["class"] == "incomplete"],
        "outcome_counts": {o: every.count(o) for o in
                           ("pass", "fail", "blocked-source", "infra-error", "contaminated")},
        "unscored_share": unscored_share,
        "incomplete": unscored_share > max_unscored,
        "targets_met": trap_ok and (passed / scored if scored else 0) >= targets.get("overall", 0.9)
                       and unscored_share <= max_unscored,
    }


def compare(a: dict, b: dict) -> dict:
    """Exact McNemar on cases both runs scored fully: stable pass in one and not the other."""
    left = {c["id"]: c for c in a["cases"] if c["class"] not in ("incomplete", "blocked")}
    right = {c["id"]: c for c in b["cases"] if c["class"] not in ("incomplete", "blocked")}
    shared = sorted(set(left) & set(right))
    only_a = [i for i in shared if left[i]["class"] == "stable pass" and right[i]["class"] != "stable pass"]
    only_b = [i for i in shared if right[i]["class"] == "stable pass" and left[i]["class"] != "stable pass"]
    p = mcnemar_exact(len(only_a), len(only_b))
    return {"shared": len(shared), "a_only": only_a, "b_only": only_b, "p": p,
            "reading": ("a detectable difference" if p < 0.05 else
                        "no detectable difference at this suite size")}


def _pct(x: float) -> str:
    return f"{x:.0%}"


def render(result: dict) -> str:
    p1, phk = result["pass_at_1"], result["pass_hat_k"]
    lines = [
        f"# Eval trials: {Path(result['run']).name}", "",
        f"Model **{result['model'] or 'NOT RECORDED'}**, {result['trials']} trials per case, "
        f"scoring version {result['scoring_version']}, key hash {result['key_hash']}"
        + ("" if result["key_unchanged_since_start"] else
           f" (**CHANGED** since the run started: {result['key_hash_before_run']})") + ".",
        *( [f"Lessons left out: {', '.join(result['ablated'])}."] if result["ablated"] else []),
        "",
        f"- pass@1: **{p1['passed']} of {p1['scored']}** case-trials ({_pct(p1['rate'])}; "
        f"95% interval {_pct(p1['wilson95'][0])} to {_pct(p1['wilson95'][1])})",
        f"- pass^{result['trials']}: **{phk['cases']} of {phk['of']}** cases passed every trial "
        f"({_pct(phk['rate'])})",
        f"- Traps passed every trial: **{'yes' if result['traps']['every_trial_passed'] else 'NO'}** "
        f"({result['traps']['stable']} of {result['traps']['of']} stable)",
        f"- Flaky: {', '.join(map(str, result['flaky'])) or 'none'}; stable fail: "
        f"{', '.join(map(str, result['stable_fail'])) or 'none'}; blocked: "
        f"{', '.join(map(str, result['blocked'])) or 'none'}",
        f"- Outcomes: " + ", ".join(f"{k} {v}" for k, v in result["outcome_counts"].items())
        + f"; unscored share {_pct(result['unscored_share'])}"
        + (" — **INCOMPLETE**" if result["incomplete"] else ""),
        f"- Targets met: **{'yes' if result['targets_met'] else 'NO'}**", "",
        "| # | Kind | Trap | Expected | Got (per trial) | Outcomes | Class |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for c in result["cases"]:
        lines.append(f"| {c['id']} | {c['kind']} | {'yes' if c['trap'] else ''} | {c['expected']} | "
                     f"{' / '.join(map(str, c['got']))} | {' / '.join(c['outcomes'])} | **{c['class']}** |")
    notes = [c for c in result["cases"] if c["detail"]]
    if notes:
        lines += ["", "## Why trials failed or were not scored", ""]
        for c in notes:
            for d in c["detail"]:
                lines.append(f"- Case {c['id']}, {d}")
    return "\n".join(lines) + "\n"


def render_matrix(results: list[dict]) -> str:
    labels = [r["model"] or Path(r["run"]).name for r in results]
    ids = sorted({c["id"] for r in results for c in r["cases"]})
    by = [{c["id"]: c for c in r["cases"]} for r in results]
    out = ["# Model matrix", "",
           "One plugin commit and one scoring version across the matrix are required for a fair "
           "comparison; check the header of each column.", "",
           "| Model | Trials | Scoring | Key hash | pass@1 (95% interval) | pass^k | Traps every trial | Flaky |",
           "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for label, r in zip(labels, results):
        p1 = r["pass_at_1"]
        out.append(f"| {label} | {r['trials']} | {r['scoring_version']} | {r['key_hash']} | "
                   f"{p1['passed']}/{p1['scored']} ({_pct(p1['wilson95'][0])}–{_pct(p1['wilson95'][1])}) | "
                   f"{r['pass_hat_k']['cases']}/{r['pass_hat_k']['of']} | "
                   f"{'yes' if r['traps']['every_trial_passed'] else 'NO'} | {len(r['flaky'])} |")
    versions = {str(r["scoring_version"]) for r in results}
    keys = {str(r["key_hash"]) for r in results}
    if len(versions) > 1 or len(keys) > 1:
        out += ["", "**Not comparable like for like:** the runs differ in scoring version or key hash."]
    out += ["", "| # | " + " | ".join(labels) + " |", "| --- | " + " | ".join("---" for _ in labels) + " |"]
    for i in ids:
        cells = []
        for table in by:
            c = table.get(i)
            cells.append("—" if c is None else f"{c['passed']}/{c['scored']} {c['class']}")
        out.append(f"| {i} | " + " | ".join(cells) + " |")
    out += ["", "## Paired comparisons (exact McNemar on stable passes)", ""]
    for x in range(len(results)):
        for y in range(x + 1, len(results)):
            cmp = compare(results[x], results[y])
            out.append(f"- {labels[x]} vs {labels[y]}: {cmp['shared']} shared cases; only "
                       f"{labels[x]} stable: {cmp['a_only'] or 'none'}; only {labels[y]} stable: "
                       f"{cmp['b_only'] or 'none'}; p = {cmp['p']:.3f} — {cmp['reading']}.")
    return "\n".join(out) + "\n"


def ablation_record(baseline: dict, ablated: dict) -> dict:
    if baseline.get("model") != ablated.get("model"):
        raise ValueError("ablation compares runs on the same model: "
                         f"{baseline.get('model')} and {ablated.get('model')}")
    if not ablated["ablated"]:
        raise ValueError("the second run left no lesson out (eval_run --ablate)")
    base = {c["id"]: c for c in baseline["cases"]}
    flips = [c["id"] for c in ablated["cases"]
             if base.get(c["id"], {}).get("class") == "stable pass" and c["class"] != "stable pass"]
    gains = [c["id"] for c in ablated["cases"]
             if c["class"] == "stable pass" and base.get(c["id"], {}).get("class") not in (None, "stable pass")]
    cmp = compare(baseline, ablated)
    return {"lessons": ablated["ablated"], "model": ablated["model"], "trials": ablated["trials"],
            "with": {"passed": baseline["pass_at_1"]["passed"], "counted": baseline["pass_at_1"]["scored"]},
            "without": {"passed": ablated["pass_at_1"]["passed"], "counted": ablated["pass_at_1"]["scored"]},
            "cases_lost_without": flips, "cases_gained_without": gains,
            # Negative flips of the lesson: cases right without it and not with it.
            "negative_flips": gains, "mcnemar_p": cmp["p"],
            "reading": cmp["reading"], "baseline_run": baseline["run"], "ablated_run": ablated["run"]}


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    mode = argv.pop(0) if argv and argv[0] in ("matrix", "ablation") else "score"
    parser = argparse.ArgumentParser(description="Score and compare eval runs of k trials.")
    parser.add_argument("runs", nargs="+")
    parser.add_argument("--out", default=None)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--max-unscored", type=float, default=MAX_UNSCORED)
    parser.add_argument("--record", action="store_true",
                        help="ablation: append the result to the state folder's evals/ablation.jsonl")
    args = parser.parse_args(argv)
    try:
        results = [score_run(Path(run), max_unscored=args.max_unscored) for run in args.runs]
    except (OSError, ValueError, KeyError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    if mode == "score":
        if len(results) != 1:
            print("error: give one run (use `matrix` for several)", file=sys.stderr)
            return 1
        text = json.dumps(results[0], indent=2) if args.json else render(results[0])
        code = 0 if results[0]["targets_met"] else 2
    elif mode == "matrix":
        text = json.dumps(results, indent=2) if args.json else render_matrix(results)
        code = 0
    else:
        if len(results) != 2:
            print("error: ablation takes a baseline run and an ablated run", file=sys.stderr)
            return 1
        try:
            record = ablation_record(*results)
        except ValueError as error:
            print(f"error: {error}", file=sys.stderr)
            return 1
        text = json.dumps(record, indent=2)
        if args.record:
            from scripts import learn
            path = learn.ABLATION
            for lesson in record["lessons"]:
                learn.record_ablation(lesson, record["model"], record["trials"], record["with"],
                                      record["without"], record["negative_flips"])
            text += f"\nrecorded in {path}"
        code = 0
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")
        print(f"wrote {args.out}")
    else:
        print(text, end="" if text.endswith("\n") else "\n")
    return code


if __name__ == "__main__":
    sys.exit(main())
