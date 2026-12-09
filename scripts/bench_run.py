"""Run the benchmark cases against two versions of the plugin, each run isolated.

    uv run python -m scripts.bench_run --old <folder holding the earlier plugin> \
        --root <folder OUTSIDE the project> --out reports/skill-workspace/iteration-N \
        [--runs 3] [--jobs 5] [--only <case id> ...] [--configs with_skill old_skill]

Each run is its own Claude Code process (`claude -p`), started in its own folder
outside the project, so that it cannot see the project's CLAUDE.md, its reports, its
tests or another run's output:

    <root>/<case>/<config>/run-<n>/plugin/   a fresh copy of that version of the plugin
    <root>/<case>/<config>/run-<n>/work/     the folder the "user" is working in

The copy of the plugin has no CLAUDE.md, no tests, no reports, no earlier digests and
no benchmark cases. The process is started with customizations off (no CLAUDE.md, no
installed plugins, no MCP servers, no hooks) and without the tool that starts
subagents. Before a run starts, the script checks that no CLAUDE.md exists in the
run's folders or in any folder above them, and refuses a root inside the project.

`with_skill` is this working tree. `old_skill` is the folder given with --old.

When a run ends, its working folder is copied to <out>/<case>/<config>/run-<n>/outputs
with timing.json and run_meta.json beside it. A run that already has a result is not
run again, so the command can be repeated after an interruption.

This script starts `claude`; it makes no network request itself. It reads no decision
record of the user's: every input under evals/bench/inputs is an EXAMPLE.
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

from schemas import yamlsafe

ROOT = Path(__file__).resolve().parent.parent
BENCH = ROOT / "evals" / "bench"
CONFIGS = ("with_skill", "old_skill")
TOOLS = "Bash,Read,Write,Edit,Glob,Grep,WebFetch,WebSearch"
# Left out of every copy of a plugin: nothing here is part of what a user installs, and
# some of it (answer keys, earlier output, the project's own notes) would give a run
# something to copy from.
LEAVE_OUT = {"CLAUDE.md", "tests", "reports", ".git", ".pytest_cache", "__pycache__", ".claude",
             ".DS_Store", "bench", "results", "history.jsonl", "digests", "logs",
             ".state"}                      # a person's own lessons, pins and history
BUDGET_USD = "60"


class BenchError(Exception):
    pass


def load_cases(path: Path = BENCH / "cases.yaml") -> dict:
    data = yamlsafe.load(path.read_text(encoding="utf-8"))
    for case in data["cases"]:
        case["assertions"] = [item if isinstance(item, dict) else {"text": item}
                              for item in case["assertions"]]
    return data


def prompt_for(data: dict, case: dict, plugin: Path, work: Path) -> str:
    rules = case.get("rules") or data["common_rules"]
    note = (" " + case["working_folder_note"]) if case.get("working_folder_note") else \
        " (all relative paths in the request are relative to it)"
    lines = [
        data["intro"], "",
        f"- Plugin root (this is `${{CLAUDE_PLUGIN_ROOT}}`): `{plugin}`",
        f"- The folder the user is working in{note}: `{work}`",
        f"- {case['use']}", "",
        "The user's request, word for word:", "",
        '"' + case["prompt"] + '"', "",
        "Rules for this run:",
        *[f"- {rule}" for rule in rules],
    ]
    return "\n".join(lines) + "\n"


def claude_md_above(folder: Path) -> list[Path]:
    """Every CLAUDE.md (or .claude/CLAUDE.md) in the folder or in a folder above it."""
    found = []
    for place in [folder, *folder.parents]:
        for name in ("CLAUDE.md", "CLAUDE.local.md", ".claude/CLAUDE.md"):
            if (place / name).is_file():
                found.append(place / name)
    return found


def check_isolated(root: Path) -> None:
    root = root.resolve()
    project = ROOT.parent.resolve()        # the folder that holds the plugin and the user's spec
    if root == project or project in root.parents or root in [ROOT, *ROOT.parents]:
        raise BenchError(f"{root} is inside or above the project ({project}). Runs must be "
                         "isolated: give a folder outside it.")
    found = claude_md_above(root)
    if found:
        raise BenchError("a run started under this root would be given: "
                         + ", ".join(str(path) for path in found))


def make_template(source: Path, target: Path) -> None:
    """A clean copy of one version of the plugin. The source is checked before anything is
    copied, the copy is made beside the target and moved into place, and it is made again
    on every call, so that a copy left by an earlier or a refused attempt is never used."""
    if not (source / "skills").is_dir():
        raise BenchError(f"{source} does not look like the plugin (no skills/ folder)")
    pins = source / "watch" / "pins.json"
    if pins.is_file():
        try:
            pinned = json.loads(pins.read_text(encoding="utf-8"))
        except ValueError as error:
            raise BenchError(f"{pins} is not valid JSON: {error}") from None
        if pinned != {}:                    # the plugin ships the file holding {}: no pin
            raise BenchError(f"{source} has a pinned release; the watch case expects none")

    def ignore(folder: str, names: list[str]) -> set[str]:
        if ".venv" in Path(folder).parts:
            return set()                    # installed packages are copied whole
        return {name for name in names if name in LEAVE_OUT}

    part = target.with_name(target.name + ".part")
    shutil.rmtree(part, ignore_errors=True)
    try:
        shutil.copytree(source, part, ignore=ignore, symlinks=True)
        (part / "watch" / "digests").mkdir(parents=True, exist_ok=True)
        leftovers = [str(path.relative_to(part)) for path in part.rglob("CLAUDE.md")]
        if leftovers:
            raise BenchError(f"CLAUDE.md is still in the copy of {source}: {leftovers}")
        if target.exists():
            shutil.rmtree(target)
        part.rename(target)
    finally:
        shutil.rmtree(part, ignore_errors=True)


def run_env() -> dict[str, str]:
    """The environment a run is started in: this one without DA_STATE_DIR, so that a run
    reads the lessons and pins of its own copy of the plugin and never the user's."""
    return {key: value for key, value in os.environ.items() if key != "DA_STATE_DIR"}


def clone(source: Path, target: Path) -> None:
    """Copy a folder; on APFS this shares blocks until a file is changed."""
    done = subprocess.run(["cp", "-Rc", str(source), str(target)], capture_output=True, text=True)
    if done.returncode != 0:
        shutil.copytree(source, target, symlinks=True)


def usage_tokens(result: dict) -> int:
    usage = result.get("usage") or {}
    return sum(int(usage.get(key) or 0) for key in (
        "input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens"))


def run_one(data: dict, case: dict, config: str, number: int, root: Path, out: Path,
            model: str | None) -> dict:
    base = root / case["id"] / config / f"run-{number}"
    target = out / case["id"] / config / f"run-{number}"
    label = f"{case['id']}/{config}/run-{number}"
    if (target / "run_meta.json").is_file() and not json.loads(
            (target / "run_meta.json").read_text()).get("is_error"):
        return {"run": label, "skipped": "already has a result"}
    if base.exists():
        shutil.rmtree(base)
    if target.exists():
        shutil.rmtree(target)
    plugin, work = base / "plugin", base / "work"
    base.mkdir(parents=True)
    clone(root / "_templates" / config, plugin)
    if case.get("inputs"):
        shutil.copytree(BENCH / case["inputs"], work)
    else:
        work.mkdir()
    given = claude_md_above(work) + list(plugin.rglob("CLAUDE.md"))
    if given:
        raise BenchError(f"{label}: CLAUDE.md within reach: {given}")
    prompt = prompt_for(data, case, plugin, work)
    (base / "prompt.txt").write_text(prompt, encoding="utf-8")
    command = ["claude", "-p", "--safe-mode", "--tools", TOOLS, "--add-dir", str(plugin),
               "--permission-mode", "auto", "--permission-prompts", "none",
               "--output-format", "json", "--no-session-persistence",
               "--max-budget-usd", BUDGET_USD]
    if model:
        command += ["--model", model]
    started = time.time()
    began = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    done = subprocess.run(command, input=prompt, capture_output=True, text=True, cwd=work, env=run_env())
    seconds = round(time.time() - started, 1)
    (base / "stdout.json").write_text(done.stdout, encoding="utf-8")
    (base / "stderr.txt").write_text(done.stderr, encoding="utf-8")
    try:
        result = json.loads(done.stdout)
    except ValueError:
        result = {"is_error": True, "result": done.stdout[-2000:] + done.stderr[-2000:]}
    if not (work / "final_message.md").is_file() and isinstance(result.get("result"), str):
        (work / "final_message.md").write_text(result["result"], encoding="utf-8")
    target.mkdir(parents=True)
    shutil.copytree(work, target / "outputs")
    (target / "timing.json").write_text(json.dumps({
        "total_tokens": usage_tokens(result), "duration_ms": int(seconds * 1000),
        "total_duration_seconds": seconds}, indent=2) + "\n")
    meta = {
        "run": label, "configuration": config, "run_number": number, "case": case["id"],
        "started_at": began, "seconds": seconds, "exit_code": done.returncode,
        "is_error": bool(result.get("is_error")) or done.returncode != 0,
        "stopped_because": result.get("terminal_reason") or result.get("subtype"),
        "turns": result.get("num_turns"), "cost_usd": result.get("total_cost_usd"),
        "model": sorted((result.get("modelUsage") or {}).keys()),
        "permission_denials": result.get("permission_denials") or [],
        "plugin_copy": str(plugin), "working_folder": str(work),
        "isolation": {
            "outside_project": True, "claude_md_within_reach": [],
            "started_with": "--safe-mode (no CLAUDE.md, installed plugins, MCP servers or hooks)",
            "tools": TOOLS, "subagents": "not available",
            "left_out_of_plugin_copy": sorted(LEAVE_OUT)},
    }
    (target / "run_meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    return {"run": label, "seconds": seconds, "error": meta["is_error"],
            "denials": len(meta["permission_denials"]), "cost_usd": meta["cost_usd"]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--old", required=True, help="folder holding the earlier version of the plugin")
    parser.add_argument("--root", required=True, help="where the isolated runs happen; outside the project")
    parser.add_argument("--out", required=True, help="the iteration folder the results are copied to")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--jobs", type=int, default=5)
    parser.add_argument("--only", nargs="*", default=None)
    parser.add_argument("--configs", nargs="*", default=list(CONFIGS), choices=CONFIGS)
    parser.add_argument("--model", default=None)
    args = parser.parse_args(argv)
    root, out = Path(args.root).resolve(), Path(args.out).resolve()
    try:
        check_isolated(root)
        data = load_cases()
        cases = [case for case in data["cases"] if not args.only or case["id"] in args.only]
        if not cases:
            raise BenchError("no case matches --only")
        (root / "_templates").mkdir(parents=True, exist_ok=True)
        make_template(ROOT, root / "_templates" / "with_skill")
        make_template(Path(args.old).resolve(), root / "_templates" / "old_skill")
    except (BenchError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    jobs = [(case, config, number) for number in range(1, args.runs + 1)
            for case in cases for config in args.configs]
    failed = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = [pool.submit(run_one, data, case, config, number, root, out, args.model)
                   for case, config, number in jobs]
        for future in concurrent.futures.as_completed(futures):
            try:
                row = future.result()
            except Exception as error:      # one run failing to start must not stop the rest
                row, failed = {"error": True, "message": str(error)}, failed + 1
            else:
                failed += 1 if row.get("error") else 0
            print(json.dumps(row), flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
