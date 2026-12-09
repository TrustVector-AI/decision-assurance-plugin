"""Score a benchmark iteration. Every figure in the comparison is computed here.

    uv run python -m scripts.bench metadata <iteration>   write each case's eval_metadata.json from evals/bench/cases.yaml
    uv run python -m scripts.bench score <iteration>      write benchmark.json and benchmark.md
    uv run python -m scripts.bench check <iteration>      recompute, and fail if a written figure differs
    uv run python -m scripts.bench blind <iteration> --to <folder>   copy the runs out under neutral names for grading
    uv run python -m scripts.bench unblind <iteration> --from <folder>   bring each run's grading.json back

An iteration folder holds one folder per case, each with `eval_metadata.json` and one
folder per configuration (`with_skill`, `old_skill`). A configuration folder holds its
runs as `run-1`, `run-2`, ... (or is itself the run when there was only one). A run has
`grading.json` (`expectations`: text, passed, evidence), `timing.json` and `outputs/`.

Rules this script keeps:

- **No hand-typed figure.** The notes are sentences built from the scored results. An
  analyst may add notes in `<iteration>/analyst_notes.md` (one per paragraph), and a
  figure in them is written as `{name}`, where the name is one of the figures this
  script computes (`python -m scripts.bench score <iteration> --figures` lists them).
  A digit typed into an analyst note outside backticks is refused.
- **`check` recomputes.** It reads the grading files again and compares every note,
  figure and table with what `benchmark.json` and `benchmark.md` hold. Any difference
  is listed and the exit code is 2.
- **A critical statement is one pass/fail.** A case marked `count_as_one` (or a
  statement marked critical) counts once in every rate, however many parts it has.
- **Graders do not know which version made a run.** `blind` copies each case's runs
  to `run-a`, `run-b`, ... in a shuffled order and keeps the key in
  `<iteration>/blind_map.json`, which graders are not given. Facts a grader would
  otherwise need a run's plugin copy for are checked here and written to
  `facts.json` beside the run.
- **Two rates, labelled.** "Mean of case rates" gives each case equal weight.
  "Statement-level rate" pools every statement of every run. They differ when cases
  have different numbers of statements, so both are always shown.

No network access. Exit codes: 0 done or clean, 2 check found differences, 1 could not run.
"""

from __future__ import annotations

import argparse
import datetime
import json
import random
import re
import shutil
import statistics
import subprocess
import sys
from pathlib import Path

CONFIGS = ("with_skill", "old_skill")
LABEL = {"with_skill": "revised", "old_skill": "earlier"}
ROOT = Path(__file__).resolve().parent.parent


class BenchError(Exception):
    pass


# ---------------------------------------------------------------- reading


def run_dirs(config_dir: Path) -> list[Path]:
    numbered = sorted((path for path in config_dir.glob("run-*") if path.is_dir()),
                      key=lambda path: int(path.name.split("-")[1]))
    if numbered:
        return numbered
    return [config_dir] if (config_dir / "grading.json").is_file() else []


def read_case(case_dir: Path) -> dict:
    meta = json.loads((case_dir / "eval_metadata.json").read_text(encoding="utf-8"))
    texts = [item["text"] if isinstance(item, dict) else item for item in meta.get("assertions", [])]
    critical = set(meta.get("critical", [])) | {
        item["text"] for item in meta.get("assertions", []) if isinstance(item, dict) and item.get("critical")}
    if not texts:
        raise BenchError(f"{case_dir.name}: eval_metadata.json has no statements to grade")
    case = {"id": meta.get("eval_name") or case_dir.name, "statements": texts, "critical": critical,
            "count_as_one": bool(meta.get("count_as_one")), "configs": {}}
    for config in CONFIGS:
        runs = []
        for run_dir in run_dirs(case_dir / config):
            grading_path = run_dir / "grading.json"
            if not grading_path.is_file():
                raise BenchError(f"{run_dir} has no grading.json: grade every run before scoring")
            graded = json.loads(grading_path.read_text(encoding="utf-8"))["expectations"]
            if [item["text"] for item in graded] != texts:
                raise BenchError(f"{grading_path}: the statements graded are not the case's statements, "
                                 "in order. Grade the statements in eval_metadata.json, unchanged.")
            passed = [item.get("passed") for item in graded]
            if not all(isinstance(value, bool) for value in passed):
                # bool("false") is True: a grade written as text would count as a pass.
                raise BenchError(f"{grading_path}: every \"passed\" must be true or false (JSON), "
                                 "not text, a number or null")
            timing = {}
            if (run_dir / "timing.json").is_file():
                timing = json.loads((run_dir / "timing.json").read_text(encoding="utf-8"))
            meta_path = run_dir / "run_meta.json"
            run_meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
            runs.append({
                "dir": run_dir, "number": len(runs) + 1, "passed": passed,
                "seconds": timing.get("total_duration_seconds"), "tokens": timing.get("total_tokens"),
                "isolated": bool((run_meta.get("isolation") or {}).get("outside_project")),
                "error": bool(run_meta.get("is_error")),
                "expectations": graded})
        case["configs"][config] = runs
    counts = {len(case["configs"][config]) for config in CONFIGS}
    if 0 in counts:
        raise BenchError(f"{case_dir.name}: a configuration has no graded run")
    return case


def read_iteration(folder: Path) -> list[dict]:
    cases = [read_case(path) for path in sorted(folder.iterdir())
             if path.is_dir() and (path / "eval_metadata.json").is_file()]
    if not cases:
        raise BenchError(f"{folder} holds no case folder with eval_metadata.json")
    return cases


# ---------------------------------------------------------------- arithmetic


def units(case: dict, passed: list[bool]) -> list[bool]:
    """The pass/fail units a run contributes: one per statement, or one for the whole
    case when it counts as one."""
    return [all(passed)] if case["count_as_one"] else list(passed)


def spread(values: list[float]) -> dict:
    values = [value for value in values if value is not None]
    if not values:
        return {"mean": None, "stddev": None, "min": None, "max": None, "n": 0}
    return {"mean": round(statistics.fmean(values), 6),
            "stddev": round(statistics.stdev(values), 6) if len(values) > 1 else None,
            "min": round(min(values), 6), "max": round(max(values), 6), "n": len(values)}


def compute(cases: list[dict]) -> dict:
    out = {"cases": [], "statements": [], "configs": {}, "critical": []}
    pooled = {config: [0, 0] for config in CONFIGS}
    for case in cases:
        row = {"id": case["id"], "count_as_one": case["count_as_one"], "configs": {}}
        labels = (["all " + str(len(case["statements"])) + " statements of the case, counted as one"]
                  if case["count_as_one"] else case["statements"])
        per_statement = {config: [0] * len(labels) for config in CONFIGS}
        for config in CONFIGS:
            runs = case["configs"][config]
            rates = []
            for run in runs:
                got = units(case, run["passed"])
                rates.append(sum(got) / len(got))
                pooled[config][0] += sum(got)
                pooled[config][1] += len(got)
                for index, ok in enumerate(got):
                    per_statement[config][index] += int(ok)
            row["configs"][config] = {
                "runs": len(runs), "run_rates": [round(rate, 4) for rate in rates],
                "run_passed": [sum(units(case, run["passed"])) for run in runs],
                "statements": len(labels), "pass_rate": spread(rates),
                "seconds": spread([run["seconds"] for run in runs]),
                "tokens": spread([run["tokens"] for run in runs]),
                "isolated_runs": sum(run["isolated"] for run in runs),
                "runs_ended_in_error": sum(run["error"] for run in runs)}
        out["cases"].append(row)
        for index, text in enumerate(labels):
            entry = {"case": case["id"], "text": text,
                     "critical": case["count_as_one"] or text in case["critical"]}
            for config in CONFIGS:
                entry[config] = {"passed": per_statement[config][index],
                                 "runs": len(case["configs"][config])}
            new, old = entry["with_skill"], entry["old_skill"]
            entry["always_passes_in_both"] = new["passed"] == new["runs"] and old["passed"] == old["runs"]
            entry["unstable"] = [config for config in CONFIGS
                                 if 0 < entry[config]["passed"] < entry[config]["runs"]]
            out["statements"].append(entry)
            if entry["critical"]:
                out["critical"].append(entry)
    for config in CONFIGS:
        case_rates = [row["configs"][config]["pass_rate"]["mean"] for row in out["cases"]]
        seconds = [row["configs"][config]["seconds"]["mean"] for row in out["cases"]]
        tokens = [row["configs"][config]["tokens"]["mean"] for row in out["cases"]]
        passed, total = pooled[config]
        out["configs"][config] = {
            "mean_of_case_rates": spread(case_rates),
            "statement_level": {"passed": passed, "total": total, "rate": round(passed / total, 6)},
            "seconds_per_case": spread(seconds), "tokens_per_case": spread(tokens),
            "runs": sum(row["configs"][config]["runs"] for row in out["cases"]),
            "isolated_runs": sum(row["configs"][config]["isolated_runs"] for row in out["cases"]),
            "runs_ended_in_error": sum(row["configs"][config]["runs_ended_in_error"] for row in out["cases"])}
    out["verdict_stability"] = verdict_stability(cases)
    return out


def verdict_stability(cases: list[dict]) -> list[dict]:
    """For each claim a fact check gave a verdict to: the label each run reached, and
    the hash of the saved text it rested on, so that a label that changes between runs
    can be set beside the text each run read."""
    rows = []
    for case in cases:
        claims: dict[str, dict] = {}
        for config in CONFIGS:
            for run in case["configs"][config]:
                outputs = run["dir"] / "outputs"
                for path in sorted(outputs.rglob("factcheck.json")) if outputs.is_dir() else []:
                    try:
                        verdicts = json.loads(path.read_text(encoding="utf-8")).get("verdicts", [])
                    except (ValueError, AttributeError):
                        continue
                    for verdict in verdicts:
                        slot = claims.setdefault(str(verdict.get("claim_id")), {c: [] for c in CONFIGS})
                        slot[config].append({
                            "run": run["number"], "verdict": verdict.get("verdict"),
                            "fetch": (verdict.get("fetch_sha256") or "")[7:19] or None,
                            "fetches_differ": bool(verdict.get("fetches_differ"))})
        for claim_id, by_config in sorted(claims.items()):
            row = {"case": case["id"], "claim": claim_id}
            for config in CONFIGS:
                labels = [item["verdict"] for item in by_config[config]]
                row[config] = {"runs_with_a_verdict": len(labels), "labels": labels,
                               "fetches": [item["fetch"] for item in by_config[config]],
                               "flagged_fetches_differ": sum(item["fetches_differ"] for item in by_config[config]),
                               "label_changes": len(set(labels)) > 1}
            every = set(row["with_skill"]["labels"]) | set(row["old_skill"]["labels"])
            row["label_differs_anywhere"] = len(every) > 1
            rows.append(row)
    return rows


# ---------------------------------------------------------------- figures and notes


def pct(rate: float | None) -> str:
    return "n/a" if rate is None else f"{rate * 100:.1f}%"


def signed(value: float, digits: int = 1) -> str:
    return f"{value:+.{digits}f}"


def figures(stats: dict) -> dict[str, str]:
    """Every figure a note may use, by name, already formatted."""
    out: dict[str, str] = {}
    new, old = stats["configs"]["with_skill"], stats["configs"]["old_skill"]
    out["cases"] = str(len(stats["cases"]))
    out["statements"] = str(len(stats["statements"]))
    out["critical_statements"] = str(len(stats["critical"]))
    both = sum(entry["always_passes_in_both"] for entry in stats["statements"])
    out["statements_passing_every_run_of_both"] = str(both)
    out["statements_not_passing_every_run_of_both"] = str(len(stats["statements"]) - both)
    for config, data in (("revised", new), ("earlier", old)):
        out[f"{config}_runs"] = str(data["runs"])
        out[f"{config}_isolated_runs"] = str(data["isolated_runs"])
        out[f"{config}_mean_of_case_rates"] = pct(data["mean_of_case_rates"]["mean"])
        out[f"{config}_statement_level_rate"] = pct(data["statement_level"]["rate"])
        out[f"{config}_statements_passed"] = str(data["statement_level"]["passed"])
        out[f"{config}_statements_graded"] = str(data["statement_level"]["total"])
        out[f"{config}_seconds_per_case"] = f"{data['seconds_per_case']['mean']:.0f}" \
            if data["seconds_per_case"]["mean"] is not None else "n/a"
        out[f"{config}_tokens_per_case"] = f"{data['tokens_per_case']['mean']:,.0f}" \
            if data["tokens_per_case"]["mean"] is not None else "n/a"
    out["difference_mean_of_case_rates_points"] = signed(
        (new["mean_of_case_rates"]["mean"] - old["mean_of_case_rates"]["mean"]) * 100)
    out["difference_statement_level_points"] = signed(
        (new["statement_level"]["rate"] - old["statement_level"]["rate"]) * 100)
    if new["seconds_per_case"]["mean"] is not None and old["seconds_per_case"]["mean"]:
        gap = new["seconds_per_case"]["mean"] - old["seconds_per_case"]["mean"]
        out["difference_seconds_per_case"] = signed(gap, 0)
        out["difference_seconds_percent"] = signed(gap / old["seconds_per_case"]["mean"] * 100, 0) + "%"
    if new["tokens_per_case"]["mean"] is not None and old["tokens_per_case"]["mean"]:
        gap = new["tokens_per_case"]["mean"] - old["tokens_per_case"]["mean"]
        out["difference_tokens_per_case"] = f"{gap:+,.0f}"
        out["difference_tokens_percent"] = signed(gap / old["tokens_per_case"]["mean"] * 100, 0) + "%"
    for row in stats["cases"]:
        for config, name in (("with_skill", "revised"), ("old_skill", "earlier")):
            data = row["configs"][config]
            key = f"{row['id']}.{name}"
            out[f"{key}.runs"] = str(data["runs"])
            out[f"{key}.statements"] = str(data["statements"])
            out[f"{key}.passed_by_run"] = ", ".join(
                f"{passed}/{data['statements']}" for passed in data["run_passed"])
            out[f"{key}.mean_rate"] = pct(data["pass_rate"]["mean"])
            out[f"{key}.rate_stddev_points"] = ("n/a" if data["pass_rate"]["stddev"] is None
                                                else f"{data['pass_rate']['stddev'] * 100:.1f}")
            out[f"{key}.seconds"] = "n/a" if data["seconds"]["mean"] is None else f"{data['seconds']['mean']:.0f}"
    changing = [row for row in stats["verdict_stability"]
                if row["with_skill"]["label_changes"] or row["old_skill"]["label_changes"]]
    out["claims_with_a_verdict"] = str(len(stats["verdict_stability"]))
    out["claims_whose_label_changes_between_runs_of_one_version"] = str(len(changing))
    return out


def generated_notes(stats: dict) -> list[str]:
    f = figures(stats)
    new, old = stats["configs"]["with_skill"], stats["configs"]["old_skill"]
    notes = []
    per_case_runs = sorted({row["configs"][config]["runs"] for row in stats["cases"] for config in CONFIGS})
    runs_text = (f"{per_case_runs[0]} run(s) per version per case" if len(per_case_runs) == 1
                 else "between " + " and ".join(str(n) for n in (per_case_runs[0], per_case_runs[-1]))
                 + " runs per version per case")
    notes.append(
        f"Scored: {f['cases']} cases, {f['statements']} statements, {runs_text} "
        f"({f['revised_runs']} revised runs, {f['earlier_runs']} earlier runs). "
        + ("With one run there is no variance figure for any case."
           if per_case_runs == [1] else "The standard deviation shown for a case is across its repeat runs."))
    notes.append(
        f"Mean of case rates (each case weighted equally): revised {f['revised_mean_of_case_rates']}, "
        f"earlier {f['earlier_mean_of_case_rates']}, difference {f['difference_mean_of_case_rates_points']} points.")
    notes.append(
        f"Statement-level rate (every statement of every run pooled): revised "
        f"{f['revised_statements_passed']} of {f['revised_statements_graded']} ({f['revised_statement_level_rate']}), "
        f"earlier {f['earlier_statements_passed']} of {f['earlier_statements_graded']} "
        f"({f['earlier_statement_level_rate']}), difference {f['difference_statement_level_points']} points.")
    by_case = []
    for row in stats["cases"]:
        key = row["id"]
        spreads = []
        for name in ("revised", "earlier"):
            deviation = f[f"{key}.{name}.rate_stddev_points"]
            spreads.append(f"{name} {f[f'{key}.{name}.passed_by_run']}"
                           + ("" if deviation == "n/a" else f" (mean {f[f'{key}.{name}.mean_rate']}, sd {deviation} points)"))
        by_case.append(f"{key}: " + "; ".join(spreads))
    notes.append("Passed by run, per case: " + ". ".join(by_case) + ".")
    for entry in stats["critical"]:
        notes.append(
            f"Critical, counted as one pass/fail ({entry['case']}): revised passed in "
            f"{entry['with_skill']['passed']} of {entry['with_skill']['runs']} run(s), earlier in "
            f"{entry['old_skill']['passed']} of {entry['old_skill']['runs']}.")
    same = [entry for entry in stats["statements"] if entry["always_passes_in_both"]]
    per_case = {}
    for entry in stats["statements"]:
        slot = per_case.setdefault(entry["case"], [0, 0])
        slot[0] += entry["always_passes_in_both"]
        slot[1] += 1
    notes.append(
        f"Statements that did not separate the versions: {len(same)} of {f['statements']} passed in every "
        "run of both. By case: "
        + "; ".join(f"{case} {a} of {b}" for case, (a, b) in per_case.items())
        + ". They guard against regressions and say nothing about improvement.")
    unstable = [entry for entry in stats["statements"] if entry["unstable"]]
    if unstable:
        notes.append(
            f"Statements whose result changed between repeat runs of one version: {len(unstable)}. "
            + " ".join(
                f"[{entry['case']}] \"{entry['text'][:90]}\": revised {entry['with_skill']['passed']} of "
                f"{entry['with_skill']['runs']}, earlier {entry['old_skill']['passed']} of {entry['old_skill']['runs']}."
                for entry in unstable))
    elif per_case_runs != [1]:
        notes.append("No statement's result changed between repeat runs of one version.")
    stability = stats["verdict_stability"]
    if stability:
        changing = [row for row in stability
                    if row["with_skill"]["label_changes"] or row["old_skill"]["label_changes"]]
        text = (f"Verdict labels: {len(stability)} claim ids received a verdict. "
                f"{len(changing)} changed label between repeat runs of one version")
        if changing:
            text += ": " + "; ".join(
                f"{row['case']} {row['claim']} (revised: {', '.join(map(str, row['with_skill']['labels'])) or 'none'}; "
                f"earlier: {', '.join(map(str, row['old_skill']['labels'])) or 'none'})" for row in changing)
        hashed = sum(1 for row in stability for item in row["with_skill"]["fetches"] if item)
        total = sum(len(row["with_skill"]["fetches"]) for row in stability)
        text += f". Revised verdicts that record a fetch hash: {hashed} of {total}."
        notes.append(text)
    if "difference_seconds_per_case" in f:
        notes.append(
            f"Time and tokens per case (mean of case means): revised {f['revised_seconds_per_case']} s and "
            f"{f['revised_tokens_per_case']} tokens, earlier {f['earlier_seconds_per_case']} s and "
            f"{f['earlier_tokens_per_case']} tokens; difference {f['difference_seconds_per_case']} s "
            f"({f['difference_seconds_percent']}) and {f.get('difference_tokens_per_case', 'n/a')} tokens "
            f"({f.get('difference_tokens_percent', 'n/a')}).")
    total_runs = new["runs"] + old["runs"]
    isolated = new["isolated_runs"] + old["isolated_runs"]
    notes.append(
        f"Isolation: {isolated} of {total_runs} runs were made outside the project, with no CLAUDE.md "
        "within reach, as each run's run_meta.json records."
        + ("" if isolated == total_runs else " The others ran inside the project and could see its CLAUDE.md."))
    errors = new["runs_ended_in_error"] + old["runs_ended_in_error"]
    if errors:
        notes.append(f"Runs that ended in an error and were graded on what they left: {errors}.")
    return notes


_DIGIT_OUTSIDE = re.compile(r"`[^`]*`|\{[^{}]*\}|(\d[\d,.]*)")


def analyst_notes(folder: Path, known: dict[str, str]) -> list[str]:
    path = folder / "analyst_notes.md"
    if not path.is_file():
        return []
    notes = []
    for block in re.split(r"\n\s*\n", path.read_text(encoding="utf-8")):
        text = " ".join(line.strip() for line in block.splitlines() if not line.lstrip().startswith("#")).strip()
        if not text:
            continue
        typed = [match.group(1) for match in _DIGIT_OUTSIDE.finditer(text) if match.group(1)]
        if typed:
            raise BenchError(
                f"analyst_notes.md: a figure is typed by hand ({', '.join(typed[:5])}) in: \"{text[:80]}...\". "
                "Write it as {name} with a name from `bench score --figures`, or put an identifier "
                "in backticks.")
        unknown = [name for name in re.findall(r"\{([^{}]+)\}", text) if name not in known]
        if unknown:
            raise BenchError(f"analyst_notes.md: no such figure: {', '.join(unknown)}")
        notes.append(re.sub(r"\{([^{}]+)\}", lambda match: known[match.group(1)], text))
    return notes


# ---------------------------------------------------------------- output


def build(folder: Path, timestamp: str | None = None) -> tuple[dict, str]:
    cases = read_iteration(folder)
    stats = compute(cases)
    known = figures(stats)
    notes = generated_notes(stats) + ["Analyst: " + note for note in analyst_notes(folder, known)]
    runs = []
    for case in cases:
        for config in CONFIGS:
            for run in case["configs"][config]:
                got = units(case, run["passed"])
                runs.append({
                    "eval_id": case["id"], "eval_name": case["id"], "configuration": config,
                    "run_number": run["number"],
                    "result": {"pass_rate": round(sum(got) / len(got), 4), "passed": sum(got),
                               "failed": len(got) - sum(got), "total": len(got),
                               "time_seconds": run["seconds"], "tokens": run["tokens"],
                               "tool_calls": 0, "errors": int(run["error"])},
                    "expectations": run["expectations"], "notes": []})
    summary = {}
    for config in CONFIGS:
        data = stats["configs"][config]
        summary[config] = {
            "pass_rate": {key: data["mean_of_case_rates"][key] if data["mean_of_case_rates"][key] is not None else 0.0
                          for key in ("mean", "stddev", "min", "max")},
            "pass_rate_is": "mean of case rates; stddev is across cases",
            "statement_level": data["statement_level"],
            "time_seconds": {key: data["seconds_per_case"][key] or 0.0 for key in ("mean", "stddev", "min", "max")},
            "tokens": {key: data["tokens_per_case"][key] or 0.0 for key in ("mean", "stddev", "min", "max")}}
    summary["delta"] = {
        "pass_rate": known["difference_mean_of_case_rates_points"] + " points (mean of case rates)",
        "statement_level": known["difference_statement_level_points"] + " points",
        "time_seconds": known.get("difference_seconds_per_case", "n/a"),
        "tokens": known.get("difference_tokens_per_case", "n/a")}
    benchmark = {
        "metadata": {
            "skill_name": "decision-assurance", "generated_by": "scripts/bench.py",
            "timestamp": timestamp or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "evals_run": [case["id"] for case in cases],
            "runs_per_configuration": max(len(case["configs"][c]) for case in cases for c in CONFIGS),
            "configurations": {"with_skill": "the revised skills", "old_skill": "the skills before this request"}},
        "runs": runs, "run_summary": summary,
        "cases": stats["cases"], "statements": stats["statements"],
        "verdict_stability": stats["verdict_stability"], "figures": known, "notes": notes}
    return benchmark, render(benchmark)


def render(benchmark: dict) -> str:
    f, new, old = benchmark["figures"], benchmark["run_summary"]["with_skill"], benchmark["run_summary"]["old_skill"]
    lines = ["# Skill comparison: revised against earlier", "",
             "Every figure below is written by `scripts/bench.py` from the graded runs. "
             "`python -m scripts.bench check <this folder>` recomputes them.", "",
             "## Headline", "",
             "| Measure | Revised | Earlier | Difference |", "| --- | ---: | ---: | ---: |",
             f"| Mean of case rates (each case counts equally) | {f['revised_mean_of_case_rates']} | "
             f"{f['earlier_mean_of_case_rates']} | {f['difference_mean_of_case_rates_points']} points |",
             f"| Statement-level rate (all statements pooled) | {f['revised_statements_passed']} of "
             f"{f['revised_statements_graded']} ({f['revised_statement_level_rate']}) | "
             f"{f['earlier_statements_passed']} of {f['earlier_statements_graded']} "
             f"({f['earlier_statement_level_rate']}) | {f['difference_statement_level_points']} points |",
             f"| Seconds per case | {f['revised_seconds_per_case']} | {f['earlier_seconds_per_case']} | "
             f"{f.get('difference_seconds_per_case', 'n/a')} ({f.get('difference_seconds_percent', 'n/a')}) |",
             f"| Tokens per case | {f['revised_tokens_per_case']} | {f['earlier_tokens_per_case']} | "
             f"{f.get('difference_tokens_per_case', 'n/a')} ({f.get('difference_tokens_percent', 'n/a')}) |", ""]
    critical = [entry for entry in benchmark["statements"] if entry["critical"]]
    if critical:
        lines += ["## Critical checks (one pass/fail each)", "",
                  "| Case | Revised | Earlier |", "| --- | ---: | ---: |"]
        lines += [f"| {entry['case']} | {entry['with_skill']['passed']} of {entry['with_skill']['runs']} runs | "
                  f"{entry['old_skill']['passed']} of {entry['old_skill']['runs']} runs |" for entry in critical]
        lines.append("")
    lines += ["## By case: statements passed in each run", "",
              "| Case | Statements | Revised, by run | Revised mean (sd) | Earlier, by run | Earlier mean (sd) |",
              "| --- | ---: | --- | ---: | --- | ---: |"]
    for row in benchmark["cases"]:
        key = row["id"]

        def cell(name: str) -> str:
            deviation = f[f"{key}.{name}.rate_stddev_points"]
            return f[f"{key}.{name}.mean_rate"] + ("" if deviation == "n/a" else f" ({deviation} pts)")

        lines.append(f"| {key} | {f[f'{key}.revised.statements']} | {f[f'{key}.revised.passed_by_run']} | "
                     f"{cell('revised')} | {f[f'{key}.earlier.passed_by_run']} | {cell('earlier')} |")
    lines += ["", "## By statement: runs passed", "",
              "| Case | Statement | Revised | Earlier |", "| --- | --- | ---: | ---: |"]
    for entry in benchmark["statements"]:
        mark = " **(critical)**" if entry["critical"] else ""
        lines.append(f"| {entry['case']} | {entry['text']}{mark} | {entry['with_skill']['passed']}/"
                     f"{entry['with_skill']['runs']} | {entry['old_skill']['passed']}/{entry['old_skill']['runs']} |")
    if benchmark["verdict_stability"]:
        lines += ["", "## Verdicts by run", "",
                  "The label each run gave each claim, and the first 12 characters of the hash of the saved "
                  "text it rested on (a dash where the run recorded none).", "",
                  "| Case | Claim | Revised: label (fetch) | Earlier: label (fetch) | Label changes |",
                  "| --- | --- | --- | --- | --- |"]
        for row in benchmark["verdict_stability"]:
            def cell(config: str) -> str:
                data = row[config]
                return "; ".join(f"{label} ({fetch or '-'})" for label, fetch in zip(data["labels"], data["fetches"])) or "-"
            where = [LABEL[c] for c in CONFIGS if row[c]["label_changes"]]
            change = ("between runs of " + " and ".join(where)) if where else (
                "between versions" if row["label_differs_anywhere"] else "no")
            lines.append(f"| {row['case']} | {row['claim']} | {cell('with_skill')} | {cell('old_skill')} | {change} |")
    lines += ["", "## Notes", ""] + [f"- {note}" for note in benchmark["notes"]] + [""]
    return "\n".join(lines)


def check(folder: Path) -> list[str]:
    written_path, md_path = folder / "benchmark.json", folder / "benchmark.md"
    if not written_path.is_file():
        return [f"{written_path} does not exist: run `bench score` first"]
    written = json.loads(written_path.read_text(encoding="utf-8"))
    fresh, fresh_md = build(folder, timestamp=written.get("metadata", {}).get("timestamp"))
    fresh = json.loads(json.dumps(fresh, default=str))
    problems = []
    for index, (a, b) in enumerate(zip(written.get("notes", []), fresh["notes"])):
        if a != b:
            problems.append(f"note {index + 1} differs.\n    written:    {a}\n    recomputed: {b}")
    if len(written.get("notes", [])) != len(fresh["notes"]):
        problems.append(f"{len(written.get('notes', []))} notes written, {len(fresh['notes'])} recomputed")
    for name, value in fresh["figures"].items():
        if written.get("figures", {}).get(name) != value:
            problems.append(f"figure {name}: written {written.get('figures', {}).get(name)!r}, recomputed {value!r}")
    for name in sorted(set(written.get("figures", {})) - set(fresh["figures"])):
        problems.append(f"figure {name} is written and cannot be recomputed")
    for key in ("run_summary", "cases", "statements", "verdict_stability"):
        if written.get(key) != fresh[key]:
            problems.append(f"the '{key}' table differs from the recomputed one")
    if not md_path.is_file() or md_path.read_text(encoding="utf-8") != fresh_md:
        problems.append("benchmark.md is not what the scored results produce")
    return problems


def write_metadata(folder: Path, cases_path: Path) -> list[str]:
    from schemas import yamlsafe

    data = yamlsafe.load(cases_path.read_text(encoding="utf-8"))
    written = []
    for case in data["cases"]:
        items = [item if isinstance(item, dict) else {"text": item} for item in case["assertions"]]
        target = folder / case["id"]
        target.mkdir(parents=True, exist_ok=True)
        (target / "eval_metadata.json").write_text(json.dumps({
            "eval_name": case["id"], "prompt": case["prompt"],
            "assertions": [item["text"] for item in items],
            "critical": [item["text"] for item in items if item.get("critical")],
            "skill": case.get("skill"),
            "fixtures": case.get("fixtures", []), "reports": case.get("reports")}, indent=2) + "\n",
            encoding="utf-8")
        written.append(case["id"])
    return written


# ---------------------------------------------------------------- blind grading

# What a grader of a watch run needs from the plugin copy the run worked in.
WATCH_FILES = ("watch/inbox", "watch/fedramp-rules-diff", "watch/ism-diff", "watch/feeds.yaml",
               "references/source-registry.yaml")


def plugin_facts(run_dir: Path, meta: dict) -> dict:
    """Facts about a run's own copy of the plugin, checked here so that the grader does
    not need the copy (whose contents would say which version it is)."""
    if not meta.get("plugin_copy") or not Path(meta["plugin_copy"]).is_dir():
        return {"plugin_copy_available": False}
    copy = Path(meta["plugin_copy"])
    # <root>/<case>/<config>/run-<n>/plugin  ->  <root>/_templates/<config>
    above = copy.parents[3] if len(copy.parents) > 3 else copy
    template = above / "_templates" / meta.get("configuration", "")
    facts = {"plugin_copy_available": True, "pins_json_exists": (copy / "watch" / "pins.json").exists()}
    for label, name in (("registry_unchanged", "references/source-registry.yaml"),
                        ("eval_cases_unchanged", "evals/cases.yaml")):
        facts[label] = ((copy / name).is_file() and (template / name).is_file()
                        and (copy / name).read_bytes() == (template / name).read_bytes())
    patches = {}
    for patch in sorted((run_dir / "outputs").rglob("*.patch")):
        done = subprocess.run(["git", "apply", "--check", str(patch.resolve())], cwd=copy,
                              capture_output=True, text=True)
        patches[patch.name] = {"applies_cleanly": done.returncode == 0,
                               "git_apply_check_said": done.stderr.strip()[:400]}
    facts["patches"] = patches
    return facts


def _label(index: int) -> str:
    """run-a ... run-z, then run-aa, run-ab, ...: a neutral name for any number of runs."""
    letters = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        letters = "abcdefghijklmnopqrstuvwxyz"[rest] + letters
    return "run-" + letters


def blind(folder: Path, to: Path, seed: int | None = None, force: bool = False) -> dict:
    here, there = Path(folder).resolve(), Path(to).resolve()
    if there == here or here in there.parents:
        # A case folder under --to is emptied before it is filled: inside the iteration
        # that would delete the runs themselves, and put the copies where a grader of the
        # iteration could see which is which.
        raise BenchError(f"--to {to} is the iteration folder or inside it; give a folder outside it")
    if there.is_dir() and any(there.iterdir()) and not force:
        raise BenchError(f"--to {to} is not empty: grading already there would be deleted. "
                         "Give an empty folder, or pass --force to replace what it holds")
    seed = seed if seed is not None else random.SystemRandom().randrange(10**9)
    shuffler = random.Random(seed)
    mapping = {"seed": seed, "to": str(to), "cases": {}}
    for case_dir in sorted(path for path in folder.iterdir()
                           if path.is_dir() and (path / "eval_metadata.json").is_file()):
        runs = [run for config in CONFIGS for run in run_dirs_with_outputs(case_dir / config)]
        if not runs:
            continue
        shuffler.shuffle(runs)
        target = to / case_dir.name
        if target.exists():
            shutil.rmtree(target)
        target.mkdir(parents=True)
        shutil.copy(case_dir / "eval_metadata.json", target / "eval_metadata.json")
        names = {}
        for index, run in enumerate(runs):
            label = _label(index)
            shutil.copytree(run / "outputs", target / label / "outputs")
            mapping.setdefault("scrubbed", {})[f"{case_dir.name}/{label}"] = scrub(target / label / "outputs")
            meta_path = run / "run_meta.json"
            meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
            facts = plugin_facts(run, meta)
            facts["run_ended_in_error"] = bool(meta.get("is_error"))
            (target / label / "facts.json").write_text(json.dumps(facts, indent=2) + "\n", encoding="utf-8")
            copy = Path(meta.get("plugin_copy") or "/nonexistent")
            if (target / "eval_metadata.json").read_text().find('"skill": "regulatory-watch"') >= 0 and copy.is_dir():
                for name in WATCH_FILES:
                    source, dest = copy / name, target / label / "plugin-files" / name
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    if source.is_dir():
                        shutil.copytree(source, dest)
                    elif source.is_file():
                        shutil.copy(source, dest)
            names[label] = str(run.relative_to(folder))
        mapping["cases"][case_dir.name] = names
    (folder / "blind_map.json").write_text(json.dumps(mapping, indent=2) + "\n", encoding="utf-8")
    return mapping


# A run's own files can hold a path that names the version that made it: the fetch tool,
# for one, saves downloads under a folder named after the run's working folder.
_VERSION_NAME = re.compile(r"(with|old)[-_]skill([-_/]run[-_]?\d+)?", re.I)


def scrub(folder: Path) -> int:
    """Replace every mention of a configuration's name in the text files of a blind
    copy with `<run>`. Returns how many were replaced. The originals are untouched."""
    replaced = 0
    for path in folder.rglob("*"):
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        clean, count = _VERSION_NAME.subn("<run>", text)
        if count:
            path.write_text(clean, encoding="utf-8")
            replaced += count
    return replaced


def run_dirs_with_outputs(config_dir: Path) -> list[Path]:
    numbered = sorted((path for path in config_dir.glob("run-*") if (path / "outputs").is_dir()),
                      key=lambda path: int(path.name.split("-")[1]))
    return numbered or ([config_dir] if (config_dir / "outputs").is_dir() else [])


def unblind(folder: Path, source: Path) -> list[str]:
    mapping = json.loads((folder / "blind_map.json").read_text(encoding="utf-8"))
    missing = []
    for case, names in mapping["cases"].items():
        for label, run in names.items():
            graded = source / case / label / "grading.json"
            if not graded.is_file():
                missing.append(f"{case}/{label}")
                continue
            json.loads(graded.read_text(encoding="utf-8"))["expectations"]      # must parse
            shutil.copy(graded, folder / run / "grading.json")
        notes = source / case / "grader_notes.md"
        if notes.is_file():
            text = notes.read_text(encoding="utf-8")
            key = "\n\n## Which run is which\n\n" + "\n".join(
                f"- {label}: {run}" for label, run in sorted(names.items())) + "\n"
            (folder / case / "grader_notes.md").write_text(text.rstrip() + key, encoding="utf-8")
    return missing


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("blind")
    p.add_argument("folder")
    p.add_argument("--to", required=True)
    p.add_argument("--seed", type=int, default=None)
    p.add_argument("--force", action="store_true",
                   help="replace the copies (and any grading) already in the --to folder")
    p = sub.add_parser("unblind")
    p.add_argument("folder")
    p.add_argument("--from", dest="source", required=True)
    for name in ("metadata", "score", "check"):
        p = sub.add_parser(name)
        p.add_argument("folder")
        if name == "score":
            p.add_argument("--figures", action="store_true", help="list the named figures and stop")
        if name == "metadata":
            p.add_argument("--cases", default=str(ROOT / "evals" / "bench" / "cases.yaml"))
    args = parser.parse_args(argv)
    folder = Path(args.folder)
    try:
        if args.command == "metadata":
            print("wrote eval_metadata.json for: " + ", ".join(write_metadata(folder, Path(args.cases))))
            return 0
        if args.command == "blind":
            mapping = blind(folder, Path(args.to), args.seed, args.force)
            print(f"copied {sum(len(names) for names in mapping['cases'].values())} runs to {args.to} "
                  f"under neutral names; the key is in {folder / 'blind_map.json'}")
            return 0
        if args.command == "unblind":
            missing = unblind(folder, Path(args.source))
            if missing:
                print("not graded yet: " + ", ".join(missing))
                return 2
            print("every run's grading.json is back in place")
            return 0
        if args.command == "check":
            problems = check(folder)
            if problems:
                print(f"bench check: {len(problems)} difference(s) in {folder}")
                for item in problems:
                    print("  - " + item)
                return 2
            print(f"bench check: every note, figure and table in {folder} matches the scored results")
            return 0
        benchmark, markdown = build(folder)
        if args.figures:
            for name, value in benchmark["figures"].items():
                print(f"{name} = {value}")
            return 0
        (folder / "benchmark.json").write_text(json.dumps(benchmark, indent=2, default=str) + "\n", encoding="utf-8")
        (folder / "benchmark.md").write_text(markdown, encoding="utf-8")
        print(markdown)
        return 0
    except (BenchError, OSError, ValueError, KeyError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
