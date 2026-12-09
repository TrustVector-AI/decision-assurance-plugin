"""Compare one of the user's rates with a figure fetched from a rate source, and save it.

    uv run python -m scripts.rate_check --line L3 --model <model_id> --yours 185000 --fetched 132270 \
        --burden 1.35 --source bls-oews --url <page> --out reports/<id>/rate_checks.json

The comparison is arithmetic, so a script does it. `--burden` multiplies the fetched
figure before comparing (a published wage against a loaded rate). The result is a
question for the user when the difference is over the threshold. It never changes their number.
`--model` names the cost model the line is in: line ids repeat from one model to the next
(L01, L02, ...), and a comparison replaces only the saved one for the same model and line.

No network access. Exit codes: 0 compared, 1 could not compare.
"""

from __future__ import annotations

import argparse
import datetime
import json
import math
import sys
from pathlib import Path

THRESHOLD = 0.20


def compare(yours: float, fetched: float, burden: float | None = None,
            threshold: float = THRESHOLD) -> dict:
    # "not (x > 0)" and not "x <= 0": a value that is not a number is neither.
    if not (fetched > 0 and yours > 0 and math.isfinite(fetched) and math.isfinite(yours)):
        raise ValueError("both rates must be numbers greater than zero")
    if burden is not None and not (burden > 0 and math.isfinite(burden)):
        raise ValueError("the burden multiplier must be a number greater than zero")
    if not (threshold >= 0 and math.isfinite(threshold)):
        raise ValueError("the threshold must be a number, zero or more (0.20 is 20%)")
    comparable = fetched * burden if burden is not None else fetched
    difference = yours / comparable - 1
    return {
        "yours": yours,
        "fetched": fetched,
        "burden": burden,
        "comparable": comparable,
        "difference": difference,
        "difference_percent": round(difference * 100, 1),
        "threshold_percent": round(threshold * 100, 1),
        "flagged": abs(difference) > threshold,
    }


def sentence(entry: dict) -> str:
    basis = (f"{entry['fetched']:,.2f} x burden {entry['burden']:g} = {entry['comparable']:,.2f}"
             if entry["burden"] is not None else f"{entry['fetched']:,.2f}")
    direction = "above" if entry["difference"] >= 0 else "below"
    text = (f"{entry.get('line', 'rate')}: yours {entry['yours']:,.2f} is "
            f"{abs(entry['difference_percent'])}% {direction} the fetched figure ({basis}).")
    if entry["flagged"]:
        text += (f" Over the {entry['threshold_percent']}% threshold: ask the user which is right. "
                 "Do not change their number.")
    return text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare a rate with a fetched figure.")
    parser.add_argument("--line", required=True, help="cost line id")
    parser.add_argument("--model", default=None,
                        help="id of the cost model the line is in (line ids repeat between models)")
    parser.add_argument("--yours", required=True, type=float)
    parser.add_argument("--fetched", required=True, type=float)
    parser.add_argument("--burden", type=float, default=None)
    parser.add_argument("--threshold", type=float, default=THRESHOLD)
    parser.add_argument("--source", default=None, help="registry id of the rate source")
    parser.add_argument("--url", default=None)
    parser.add_argument("--out", default=None, help="JSON file to add this comparison to")
    args = parser.parse_args(argv)
    try:
        entry = {"line": args.line, **({"model": args.model} if args.model else {}),
                 "source": args.source, "url": args.url,
                 "checked_at": datetime.datetime.now(datetime.timezone.utc)
                 .strftime("%Y-%m-%dT%H:%M:%SZ"),
                 **compare(args.yours, args.fetched, args.burden, args.threshold)}
        if args.out:
            target = Path(args.out)
            existing = json.loads(target.read_text(encoding="utf-8")) if target.is_file() else []
            if not isinstance(existing, list) or not all(isinstance(item, dict) for item in existing):
                raise ValueError(f"{target} does not hold a list of comparisons; nothing was written")
            # A file written before --model existed has no `model`: it reads as None.
            existing = [item for item in existing
                        if (item.get("line"), item.get("model")) != (args.line, args.model)]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(existing + [entry], indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(sentence(entry))
    return 0


if __name__ == "__main__":
    sys.exit(main())
