"""Compare the verdicts that several runs gave the same claims: do models agree?

    uv run python -m scripts.eval_agree RUN_A RUN_B [RUN_C ...]
    uv run python -m scripts.eval_agree opus=reports/evals/r3 sonnet=reports/evals/probe-s

Each run is a folder of fact-check reports, as scripts.eval_score reads them. A run is
named by `label=folder`, else by the `model` in the folder's run.json, else by the
folder's name. Claims are matched by claim id; a claim only some runs checked is shown
but not counted.

For each claim it prints the verdict each run gave and whether they agree, and for a
disagreement the deciding facts of each side (source, quote, whether a failed fetch is
recorded), which is where models usually part: one read a passage that another could
not get verbatim. Then the agreement rate over the claims every run checked.

A run of k trials (scripts.eval_run: trial-1/, trial-2/, ...) is read as one run: its
verdict for a claim is the one most of its trials gave ("split" on a tie), and its
self-agreement (claims every trial answered alike) is printed beside it. Self-agreement
is the baseline: two models that agree less with each other than each does with itself
differ by model; below that, the difference is run-to-run noise.

It reads no answer key: it says where runs differ, not which one is right.

Exit code: 0 when every shared claim agrees, 10 when any differ, 1 on error.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from scripts.eval_score import load_verdicts

RUN_FILE = "run.json"


def run_label(spec: str) -> tuple[str, Path]:
    if "=" in spec and not Path(spec).exists():
        label, _, folder = spec.partition("=")
        return label, Path(folder)
    folder = Path(spec)
    info = folder / RUN_FILE
    if info.is_file():
        model = json.loads(info.read_text(encoding="utf-8")).get("model")
        if model:
            return f"{model} ({folder.name})", folder
    return folder.name, folder


class _Modal:
    """The verdict most trials of a run gave a claim, with the first such trial's evidence."""

    def __init__(self, verdicts: list):
        counts = Counter(v.verdict.value for v in verdicts).most_common()
        top = counts[0][1]
        winners = [label for label, n in counts if n == top]
        self.label = winners[0] if len(winners) == 1 else "split"
        self.trials = [v.verdict.value for v in verdicts]
        chosen = next((v for v in verdicts if v.verdict.value == self.label), verdicts[0])
        self.source_id, self.quote = chosen.source_id, chosen.quote
        self.fetch_failures = chosen.fetch_failures
        self.fetches_differ = getattr(chosen, "fetches_differ", False)


def trial_folders(folder: Path) -> list[Path]:
    trials = sorted(p for p in Path(folder).glob("trial-*") if p.is_dir())
    return trials or [Path(folder)]


def load_run(folder: Path) -> tuple[dict, float | None]:
    """Each claim's modal verdict over the run's trials, and the run's self-agreement."""
    per_trial = [load_verdicts(trial) for trial in trial_folders(folder)]
    claims = {cid for got in per_trial for cid in got}
    modal, alike, several = {}, 0, 0
    for cid in claims:
        seen = [got[cid] for got in per_trial if cid in got]
        modal[cid] = _Modal(seen)
        if len(seen) > 1:
            several += 1
            alike += len({v.verdict.value for v in seen}) == 1
    return modal, (alike / several if several else None)


def compare(runs: list[tuple[str, Path]]) -> dict:
    loaded = {label: load_run(folder) for label, folder in runs}
    verdicts = {label: got for label, (got, _) in loaded.items()}
    labels = [label for label, _ in runs]
    if len(set(labels)) != len(labels):
        raise ValueError("two runs have the same label: name them with label=folder")
    claims = sorted({cid for got in verdicts.values() for cid in got},
                    key=lambda c: (len(c), c))
    rows = []
    for cid in claims:
        got = {label: verdicts[label].get(cid) for label in labels}
        present = {label: v for label, v in got.items() if v is not None}
        shared = len(present) == len(labels)
        agree = len({v.label for v in present.values()}) == 1 and "split" not in {
            v.label for v in present.values()}
        rows.append({
            "claim": cid,
            "shared": shared,
            "agree": agree,
            "verdicts": {label: (v.label if v else None) for label, v in got.items()},
            "trials": {label: v.trials for label, v in present.items()},
            "evidence": {
                label: {
                    "source_id": v.source_id,
                    "quote": v.quote,
                    "fetch_failures": [f.failure for f in v.fetch_failures],
                    "fetches_differ": getattr(v, "fetches_differ", False),
                } for label, v in present.items()
            },
        })
    counted = [r for r in rows if r["shared"]]
    agreed = sum(r["agree"] for r in counted)
    return {
        "runs": labels,
        "rows": rows,
        "shared_claims": len(counted),
        "agreed": agreed,
        "rate": agreed / len(counted) if counted else None,
        "self_agreement": {label: rate for label, (_, rate) in loaded.items()},
    }


def render(result: dict) -> str:
    labels = result["runs"]
    lines = ["| Claim | " + " | ".join(labels) + " | Agree |",
             "| --- | " + " | ".join("---" for _ in labels) + " | --- |"]
    for row in result["rows"]:
        mark = ("yes" if row["agree"] else "**no**") if row["shared"] else "not in every run"
        lines.append(f"| {row['claim']} | "
                     + " | ".join(row["verdicts"][label] or "—" for label in labels)
                     + f" | {mark} |")
    disagreements = [r for r in result["rows"] if r["shared"] and not r["agree"]]
    if disagreements:
        lines.append("")
        lines.append("Where they part:")
        for row in disagreements:
            lines.append(f"- {row['claim']}:")
            for label, ev in row["evidence"].items():
                failures = ", ".join(ev["fetch_failures"]) or "none"
                quote = f"\"{ev['quote']}\"" if ev["quote"] else "no quote"
                trials = row.get("trials", {}).get(label) or []
                spread = f" (trials: {', '.join(trials)})" if len(trials) > 1 else ""
                lines.append(f"  - {label}: {row['verdicts'][label]}{spread}; source {ev['source_id'] or '—'}; "
                             f"{quote}; failed fetches recorded: {failures}"
                             + ("; fetches differ" if ev["fetches_differ"] else ""))
    lines.append("")
    if result["rate"] is None:
        lines.append("No claim was checked by every run.")
    else:
        lines.append(f"Agreement: {result['agreed']} of {result['shared_claims']} claims checked "
                     f"by every run ({result['rate']:.0%}).")
    selves = {label: rate for label, rate in result.get("self_agreement", {}).items() if rate is not None}
    if selves:
        lines.append("Self-agreement across each run's own trials (the noise baseline): "
                     + "; ".join(f"{label} {rate:.0%}" for label, rate in selves.items()) + ".")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("runs", nargs="+", help="run folders, or label=folder")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if len(args.runs) < 2:
        parser.error("give at least two runs")
    try:
        result = compare([run_label(spec) for spec in args.runs])
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2) if args.json else render(result), end="")
    disagree = any(r["shared"] and not r["agree"] for r in result["rows"])
    return 10 if disagree else 0


if __name__ == "__main__":
    sys.exit(main())
