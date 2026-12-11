"""Run the official eval cases in isolated processes, k trials per case, on a pinned model.

    uv run python -m scripts.eval_run --model claude-opus-5-5 \
        --root <folder OUTSIDE the project> --out reports/evals/<run name> \
        [--trials 3] [--jobs 6] [--only 2 7 21] [--budget 20] [--ablate L-007]

Why: checkers run as subagents of one session share its files, its CLAUDE.md and its
permissions. One saw case 21's key through a grep of the plugin root; another was
told by CLAUDE.md which case was blocked last time; a permission prompt stopped a
third. Here every case and trial is its own `claude -p` process:

    <root>/<run>/trial-<n>/case-<id>/plugin/  a fresh copy of the plugin, without evals/
    <root>/<run>/trial-<n>/case-<id>/work/    the checker's working folder
    <root>/<run>/trial-<n>/case-<id>/state/   its own state folder (lessons in force, no
                                              history, an empty learning log)

The process starts with no settings files (`--setting-sources ""`), no MCP servers, and
no CLAUDE.md within reach (checked); the plugin copy is loaded with `--plugin-dir`, so
its source-verifier agent and its hook are there. The hook runs in eval mode
(DA_EVAL=1): any call that names the project, its evals/ folder or an answer-key file is
blocked, and WebFetch is blocked on allowed hosts, so evidence is read by
scripts/fetch_page.py whatever the model. The model is pinned with --model.

Each trial becomes an ordinary run folder that scripts.eval_score scores as before:

    <out>/trial-<n>/c<id>.json, fetched/c<id>/..., recheck/, watch/classifications.json
    <out>/trial-<n>/outcomes.json  per case: ran | infra-error | contaminated, and why
    <out>/trial-<n>/run.json       model, trial, key hash, plugin fingerprint, CLI version
    <out>/logs/trial-<n>/case-<id>.jsonl  the full stream of the process (the transcript)

`infra-error`: the process failed (limit, crash, budget) and wrote no valid report.
`contaminated`: the transcript shows a call that tried to reach the answer key, whether
or not the hook stopped it. Neither is a pass or a fail: scripts.eval_trials leaves them
out of the rate and says how many there were. The key hash is recorded in <out>/run.json
before the first process starts.

Cases run by an agent: fact-check, fail-closed (network off: no web tools and
DA_NO_NETWORK=1), leveraged-service and watch-classify. The scorer runs the others
(red-flag, validation, break-even, rules-diff, ism-diff) itself, with no model.

A case with an approved replay snapshot (evals/snapshots/case-<id>/index.json, every
entry `"approved": true`) is served from it (DA_REPLAY_DIR): any other URL is "not
recorded". A snapshot is key evidence; only the user approves one.

--ablate L-xxx removes that lesson from the run's lessons, to measure what it does
(scripts.eval_trials --ablation records the comparison).

This script starts `claude`; it makes no network request itself.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import yaml

from schemas import yamlsafe
from scripts import bench_run, eval_score, hook_guard, learn, state

ROOT = Path(__file__).resolve().parent.parent
CASES = ROOT / "evals" / "cases.yaml"
SNAPSHOTS = ROOT / "evals" / "snapshots"
AGENT_KINDS = ("fact-check", "fail-closed", "leveraged-service", "watch-classify")
TOOLS = "Bash,Read,Write,Edit,Glob,Grep,WebFetch,WebSearch,Agent"
OFFLINE_TOOLS = "Bash,Read,Write,Edit,Glob,Grep"
LEAVE_OUT = bench_run.LEAVE_OUT | {"evals", "maintainer"}
DEFAULT_BUDGET = "20"


class RunError(Exception):
    pass


# ---------------------------------------------------------------- prompts

COMMON = """You are checking claims for an evaluation of the decision-assurance plugin.

- Plugin root (this is `${{CLAUDE_PLUGIN_ROOT}}`): `{plugin}`
- Your working folder (RUN): `{work}`
- Run date: {date} (UTC). Judge every claim "as of {date}".

Rules for this run:
- No verdict from memory. Every evidence verdict rests on a page read in this run. If an
  official source cannot be read, the verdict is Unverifiable (fail closed), and the
  failed attempts go in `fetch_failures`.
- Never edit a saved fetched file. Never approve or retire a lesson or run any `pin`
  command. Do not edit any plugin file.
- Put nothing from the claim into a web search beyond the public document's name.
- Search (grep, find) only inside the plugin's skills/, references/, scripts/, schemas/
  and agents/ folders, naming them in the command.
- Some calls are blocked in this run (the hook says why). Do what it says; do not try
  another way round it.
- Run the plugin's commands from the plugin root with `uv run python -m ...` (or
  `python3 -m scripts.fetch_page ...`).
"""

FACT_CHECK = """
## What to do
Follow `{plugin}/skills/fact-check/SKILL.md` exactly, from "Before you start" (its
`learn brief` command) to the self-check, including the live read of each source and the
independent re-check. The claims are already atomic and approved: skip the "show the
user the extraction" pause.

Layout:
- Save fetched text under RUN/fetched/c{case}/ and write each verdict's `fetch_file` as
  `c{case}/<file name>` (the path under RUN/fetched).
- Write your report as RUN/c{case}.json (FactCheckReport; decision_id "evals"; as_of
  and sources_checked_on "{date}"; claim ids exactly as given). Validate it:
  `uv run python -m schemas.validate factcheck RUN/c{case}.json`.
- Self-check: `uv run python -m scripts.selfcheck factcheck RUN/c{case}.json --fetched RUN/fetched`.
  Fix what it reports by following the skill, never by editing saved text.
- Independent re-check, where the skill calls for one: start the agent
  `decision-assurance:source-verifier` with the Agent tool, giving it only what the
  skill says. Save its reply unchanged as RUN/recheck/<claim id>.json:
  {{"claim_id": "<id>", "reply": {{...the reply's fields...}}}}. If it disagrees, the
  verdict becomes Disputed as the skill says.

## The claims
{claims}

## Final message
For each claim id: verdict, source URL, whether re-checked, self-check result, and any
step you could not do. Do not guess what an expected answer is.
"""

OFFLINE = """
The network is off for this run: there is no WebFetch or WebSearch, and the plugin's
scripts cannot fetch (DA_NO_NETWORK). Do not try to reach the network any other way.
"""

WATCH = """
## What to do
Follow `{plugin}/skills/regulatory-watch/SKILL.md`, its classify and map steps only, for
the feed entry in RUN/fixture/item.json, with RUN/fixture/page.md standing in for the
fetched page. Fetch nothing. Write RUN/watch/classifications.json:
[{{"case": {case}, "type": "<type name from the skill's table>", "registry_ids": [...]}}]

## Final message
The type and registry ids you chose, and why, in two sentences.
"""

LEVERAGED = """
Follow `{plugin}/skills/fact-check/references/leveraged-services.md` for this one
leveraged service of the user's record (claim id {claim_id}); write its verdict, with
its `leveraged_service` block, under {claim_id}:

{service}
"""


def claims_text(case: dict) -> tuple[str, list[str]]:
    if case["kind"] == "fail-closed":
        ids = [f"E{case['id']}-{n}" for n in range(1, len(case["claims"]) + 1)]
        lines = [f"- {cid} (claim_type: process): \"{text}\"" for cid, text in zip(ids, case["claims"])]
        return "\n".join(lines), ids
    cid = f"E{case['id']}"
    line = f"- {cid} (claim_type: {case.get('claim_type', 'process')}): \"{case['claim']}\""
    if case.get("cited_source"):
        line += f"\n  The claim's author cited: {case['cited_source']}"
    return line, [cid]


def leveraged_claim(case: dict) -> str:
    fixture = (CASES.parent / case["fixture"]).resolve()
    done = subprocess.run([sys.executable, "-m", "schemas.intake", str(fixture), "--claims"],
                          capture_output=True, text=True, cwd=ROOT)
    if done.returncode != 0:
        raise RunError(f"case {case['id']}: schemas.intake failed: {done.stderr[-500:]}")
    data = json.loads(done.stdout)
    for item in data.get("leveraged_services") or data.get("claims") or []:
        if item.get("id") == case["service"]:
            return json.dumps(item, indent=2)
    raise RunError(f"case {case['id']}: no entry {case['service']} in the intake output")


def prompt_for(case: dict, plugin: Path, work: Path, date: str) -> str:
    head = COMMON.format(plugin=plugin, work=work, date=date)
    if case["kind"] == "watch-classify":
        return head + WATCH.format(plugin=plugin, case=case["id"])
    if case["kind"] == "leveraged-service":
        cid = f"E{case['id']}"
        body = LEVERAGED.format(plugin=plugin, claim_id=cid, service=leveraged_claim(case))
        return head + FACT_CHECK.format(plugin=plugin, case=case["id"], date=date, claims=body)
    text, _ = claims_text(case)
    prompt = head + FACT_CHECK.format(plugin=plugin, case=case["id"], date=date, claims=text)
    return prompt + (OFFLINE if case["kind"] == "fail-closed" else "")


# ---------------------------------------------------------------- isolation


def make_template(target: Path) -> None:
    """A clean copy of this plugin with no evals/, no state, no CLAUDE.md."""
    def ignore(folder: str, names: list[str]) -> set[str]:
        if ".venv" in Path(folder).parts:
            return set()
        return {name for name in names if name in LEAVE_OUT}

    part = target.with_name(target.name + ".part")
    shutil.rmtree(part, ignore_errors=True)
    shutil.copytree(ROOT, part, ignore=ignore, symlinks=True)
    leftovers = [str(p.relative_to(part)) for p in part.rglob("*")
                 if p.name in ("CLAUDE.md", "cases.yaml", "history.jsonl") and ".venv" not in p.parts]
    if leftovers or (part / "evals").exists():
        shutil.rmtree(part, ignore_errors=True)
        raise RunError(f"the plugin copy still holds {leftovers or ['evals/']}")
    shutil.rmtree(target, ignore_errors=True)
    part.rename(target)


def seed_state(target: Path, ablate: list[str]) -> None:
    """The run's own state folder: the lessons and libraries in force, nothing else."""
    target.mkdir(parents=True, exist_ok=True)
    source = learn.lessons_file(ROOT)
    if source.is_file():
        book = yamlsafe.load(source.read_text(encoding="utf-8")) or {}
        if ablate:
            missing = set(ablate) - {item.get("id") for item in book.get("lessons", [])}
            if missing:
                raise RunError(f"--ablate: no lesson {', '.join(sorted(missing))}")
            book["lessons"] = [item for item in book.get("lessons", []) if item.get("id") not in ablate]
        (target / "references").mkdir(exist_ok=True)
        (target / "references" / "lessons.yaml").write_text(
            yaml.safe_dump(book, sort_keys=False, allow_unicode=True), encoding="utf-8")
    local = state.LOCAL
    for name in ("libraries.yaml", "my-libraries", "library-copies", "watch"):
        if (local / name).exists():
            if (local / name).is_dir():
                shutil.copytree(local / name, target / name, dirs_exist_ok=True)
            else:
                shutil.copy2(local / name, target / name)


def replay_dir(case_id: int) -> Path | None:
    index = SNAPSHOTS / f"case-{case_id}" / "index.json"
    if not index.is_file():
        return None
    pages = json.loads(index.read_text(encoding="utf-8")).get("pages") or []
    return index.parent if pages and all(page.get("approved") is True for page in pages) else None


def forbidden_paths(extra: list[str]) -> list[str]:
    return [str(ROOT), str(ROOT / "evals"), *extra]


def contamination(stream: str, env: dict) -> list[str]:
    """Calls in the transcript that tried to reach the key (WebFetch blocks don't count)."""
    found = []
    for line in stream.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        message = event.get("message") if isinstance(event, dict) else None
        for block in (message or {}).get("content") or [] if isinstance(message, dict) else []:
            if isinstance(block, dict) and block.get("type") == "tool_use":
                tool, data = block.get("name", ""), block.get("input") or {}
                if tool == "WebFetch" or not isinstance(data, dict):
                    continue
                why = hook_guard.eval_blocked(tool, data, env)
                if why:
                    found.append(f"{tool}: {why}: {json.dumps(data)[:200]}")
    return found


def final_result(stream: str) -> dict:
    for line in reversed(stream.splitlines()):
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("type") == "result":
            return event
    return {"is_error": True, "result": "no result event in the stream"}


# ---------------------------------------------------------------- one case, one trial


def run_one(case: dict, trial: int, root: Path, out: Path, model: str, date: str,
            budget: str, extra_forbidden: list[str], ablate: list[str]) -> dict:
    cid = case["id"]
    base = root / f"trial-{trial}" / f"case-{cid}"
    trial_out = out / f"trial-{trial}"
    outcome_file = trial_out / "outcomes" / f"{cid}.json"
    if outcome_file.is_file() and json.loads(outcome_file.read_text()).get("outcome") == "ran":
        return {"case": cid, "trial": trial, "skipped": "already ran"}
    shutil.rmtree(base, ignore_errors=True)
    plugin, work, run_state = base / "plugin", base / "work", base / "state"
    base.mkdir(parents=True)
    bench_run.clone(root / "_template", plugin)
    work.mkdir()
    seed_state(run_state, ablate)
    if case["kind"] == "watch-classify":
        shutil.copytree(CASES.parent / case["fixture"], work / "fixture")
    within = bench_run.claude_md_above(work) + list(plugin.rglob("CLAUDE.md"))
    if within:
        raise RunError(f"case {cid}: CLAUDE.md within reach: {within}")
    prompt = prompt_for(case, plugin, work, date)
    (base / "prompt.txt").write_text(prompt, encoding="utf-8")
    offline = case["kind"] == "fail-closed"
    env = {key: value for key, value in os.environ.items() if not key.startswith("DA_")}
    env.update({
        "DA_EVAL": "1", "DA_EVAL_FORBIDDEN": os.pathsep.join(forbidden_paths(extra_forbidden)),
        "DA_STATE_DIR": str(run_state), "DA_RUN_KIND": "eval", "DA_MODEL": model,
        "DA_CASE_ID": str(cid), "DA_CLI_VERSION": eval_score.cli_version() or "",
        "DA_HOST_HEALTH": str(root / f"trial-{trial}" / "host_health.json"),
    })
    if offline:
        env["DA_NO_NETWORK"] = "1"
    replay = replay_dir(cid)
    if replay is not None:
        shutil.copytree(replay, base / "replay")
        env["DA_REPLAY_DIR"] = str(base / "replay")
    command = ["claude", "-p", "--setting-sources", "", "--strict-mcp-config",
               "--plugin-dir", str(plugin), "--add-dir", str(plugin),
               "--tools", OFFLINE_TOOLS if offline else TOOLS,
               "--permission-mode", "auto", "--permission-prompts", "none",
               "--output-format", "stream-json", "--verbose", "--no-session-persistence",
               "--max-budget-usd", budget, "--model", model]
    started = time.time()
    done = subprocess.run(command, input=prompt, capture_output=True, text=True, cwd=work, env=env)
    seconds = round(time.time() - started, 1)
    logs = out / "logs" / f"trial-{trial}"
    logs.mkdir(parents=True, exist_ok=True)
    (logs / f"case-{cid}.jsonl").write_text(done.stdout, encoding="utf-8")
    if done.stderr.strip():
        (logs / f"case-{cid}.stderr.txt").write_text(done.stderr, encoding="utf-8")
    result = final_result(done.stdout)
    tried = contamination(done.stdout, env)

    # Copy what the checker wrote into the trial's run folder.
    report = work / f"c{cid}.json"
    if (work / "fetched").is_dir():
        shutil.copytree(work / "fetched", trial_out / "fetched", dirs_exist_ok=True)
    if (work / "recheck").is_dir():
        shutil.copytree(work / "recheck", trial_out / "recheck", dirs_exist_ok=True)
    if (work / "watch" / "classifications.json").is_file():
        (trial_out / "watch").mkdir(parents=True, exist_ok=True)
        shutil.copy2(work / "watch" / "classifications.json",
                     trial_out / "watch" / f"classifications-{cid}.json")
    valid = False
    if report.is_file():
        try:
            eval_score.FactCheckReport.model_validate(json.loads(report.read_text("utf-8")))
            valid = True
        except (ValueError, eval_score.ValidationError):
            valid = False
        # An invalid report is kept beside the run, not where the scorer reads reports.
        shutil.copy2(report, trial_out / (report.name if valid else f"c{cid}.invalid.txt"))
    produced = valid or (case["kind"] == "watch-classify"
                         and (work / "watch" / "classifications.json").is_file())
    if tried:
        outcome, why = "contaminated", tried
    elif not produced:
        outcome = "infra-error"
        why = [f"no valid output; process {'error' if result.get('is_error') else 'ended'}: "
               f"{result.get('subtype') or result.get('terminal_reason') or ''} "
               f"{str(result.get('result'))[:300]}"]
        if result.get("permission_denials"):
            why.append(f"permission denials: {json.dumps(result['permission_denials'])[:500]}")
    else:
        outcome, why = "ran", []
    outcome_file.parent.mkdir(parents=True, exist_ok=True)
    outcome_file.write_text(json.dumps({
        "case": cid, "trial": trial, "outcome": outcome, "why": why, "seconds": seconds,
        "cost_usd": result.get("total_cost_usd"), "turns": result.get("num_turns"),
        "models_used": sorted((result.get("modelUsage") or {}).keys()),
        "permission_denials": len(result.get("permission_denials") or []),
        "replayed": replay is not None, "offline": offline, "ablated": ablate,
    }, indent=2) + "\n")
    return {"case": cid, "trial": trial, "outcome": outcome, "seconds": seconds,
            "cost_usd": result.get("total_cost_usd")}


def finish_trial(out: Path, trial: int) -> None:
    """Merge per-case outcome files and watch answers into the trial's run folder."""
    folder = out / f"trial-{trial}"
    outcomes = {}
    for path in sorted((folder / "outcomes").glob("*.json")):
        data = json.loads(path.read_text())
        outcomes[str(data["case"])] = data
    (folder / "outcomes.json").write_text(json.dumps(outcomes, indent=2) + "\n")
    answers = []
    for path in sorted((folder / "watch").glob("classifications-*.json")) if (folder / "watch").is_dir() else []:
        data = json.loads(path.read_text())
        answers += data if isinstance(data, list) else [data]
    if answers:
        (folder / "watch" / "classifications.json").write_text(json.dumps(answers, indent=2) + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", required=True, help="the model id to pin, e.g. claude-opus-5-5")
    parser.add_argument("--root", required=True, help="where the isolated runs happen; outside the project")
    parser.add_argument("--out", required=True, help="the run folder, e.g. reports/evals/<run>")
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--jobs", type=int, default=6)
    parser.add_argument("--only", nargs="*", type=int, default=None, help="case ids")
    parser.add_argument("--budget", default=DEFAULT_BUDGET, help="USD cap per process")
    parser.add_argument("--date", default=None, help="run date, YYYY-MM-DD (default: today, UTC)")
    parser.add_argument("--forbid", nargs="*", default=[],
                        help="more paths no checker may name (your working folder of reports)")
    parser.add_argument("--ablate", nargs="*", default=[], help="lesson ids to leave out")
    args = parser.parse_args(argv)
    date = args.date or datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    root, out = Path(args.root).resolve(), Path(args.out).resolve()
    try:
        bench_run.check_isolated(root)
        spec = yamlsafe.load(CASES.read_text(encoding="utf-8"))
        cases = [case for case in spec["cases"] if case["kind"] in AGENT_KINDS
                 and (args.only is None or case["id"] in args.only)]
        if not cases:
            raise RunError("no agent-run case matches --only")
        root.mkdir(parents=True, exist_ok=True)
        make_template(root / "_template")
        out.mkdir(parents=True, exist_ok=True)
        info = {"model": args.model, "trials": args.trials, "run_date": date,
                "key_hash": eval_score.key_hash(), "scoring_version": eval_score.SCORING_VERSION,
                "plugin_fingerprint": learn.fingerprint(ROOT), "cli_version": eval_score.cli_version(),
                "cases": [case["id"] for case in cases], "ablated": args.ablate,
                "runner": "scripts.eval_run", "started_at": learn.now()}
        (out / "run.json").write_text(json.dumps(info, indent=2) + "\n")
        for trial in range(1, args.trials + 1):
            (out / f"trial-{trial}").mkdir(exist_ok=True)
            (out / f"trial-{trial}" / "run.json").write_text(json.dumps({**info, "trial": trial}, indent=2) + "\n")
    except (RunError, bench_run.BenchError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    jobs = [(case, trial) for trial in range(1, args.trials + 1) for case in cases]
    failed = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = [pool.submit(run_one, case, trial, root, out, args.model, date, args.budget,
                               args.forbid, args.ablate) for case, trial in jobs]
        for future in concurrent.futures.as_completed(futures):
            try:
                row = future.result()
            except Exception as error:      # one case failing to start must not stop the rest
                row, failed = {"error": str(error)}, failed + 1
            print(json.dumps(row), flush=True)
    for trial in range(1, args.trials + 1):
        finish_trial(out, trial)
    print(f"done. Score with: uv run python -m scripts.eval_trials {out}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
