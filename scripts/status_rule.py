"""The status table of fact-check step 6b: whether something a source states already
holds on the as-of date. The model reads; this table decides.

A claim such as "X is now called Y" or "X is in effect" can rest on a page that says the
thing already holds ("is", "has been renamed") or on an announcement that it will
("will be"). Models read an announcement differently: one calls it Supported, another
Partially supported. So the checker only records what the page says, as closed fields
with the page's own words (`status_facts` on the verdict), and this table turns those
fields into the verdict. The first row that fits decides:

    T1  in effect (and any date given has arrived)           -> Supported
    T2  announced, its date given and arrived                 -> Supported
    T3  announced, its date given and not arrived             -> Partially supported *
    T4  announced, no date given                              -> Partially supported *
    T5  announced; the claim itself speaks of the future,
        or only uses the name                                 -> Supported
    T6  proposed or withdrawn                                 -> not decided here: the
                                                                 notice table of step 6
    * with check_status "needs user confirmation"; the rationale names the date or says
      none was given.

T4 is the owner's policy (2026-12-11): an undated "will be" does not establish that the
thing holds now. T5 is checked before T2-T4: a claim about the future is not lowered by
the future tense. An "in effect" reading whose own date has not arrived is read as
announced, so a misreading of the tense cannot carry a verdict.

    python3 -m scripts.status_rule --status announced_future --claim present_status \
        [--effective 2027-06-11] --as-of 2026-12-11

prints {"row": ..., "verdict": ..., "needs_confirmation": ...}. Standard library only.
"""

from __future__ import annotations

import argparse
import datetime
import json
import re
import sys

STATUSES = ("in_effect", "announced_future", "proposed", "withdrawn")
CLAIM_ASSERTS = ("present_status", "future_status", "name_only")
ROWS = ("T1", "T2", "T3", "T4", "T5", "T6")

# Words that put a statement in the future. A quote with one of these and no date that
# has arrived is not a statement that the thing holds now.
FUTURE_WORDS = re.compile(
    r"\b(will|shall)\s+(?:\w+\s+){0,2}?(be|begin|become|take\s+effect|start|replace|apply|change)\b"
    r"|\bis\s+(?:going|scheduled|expected|planned)\s+to\b|\bupcoming\b|\bforthcoming\b",
    re.IGNORECASE)


def decide(status: str, claim_asserts: str, effective: datetime.date | None,
           as_of: datetime.date) -> dict:
    """The row, verdict and whether the user must confirm. verdict is None for T6."""
    if status not in STATUSES:
        raise ValueError(f"status must be one of {', '.join(STATUSES)}")
    if claim_asserts not in CLAIM_ASSERTS:
        raise ValueError(f"claim_asserts must be one of {', '.join(CLAIM_ASSERTS)}")
    if status in ("proposed", "withdrawn"):
        return {"row": "T6", "verdict": None, "needs_confirmation": False}
    if status == "in_effect" and (effective is None or effective <= as_of):
        return {"row": "T1", "verdict": "Supported", "needs_confirmation": False}
    # Announced, or "in effect" from a date still to come.
    if claim_asserts in ("future_status", "name_only"):
        return {"row": "T5", "verdict": "Supported", "needs_confirmation": False}
    if effective is not None and effective <= as_of:
        return {"row": "T2", "verdict": "Supported", "needs_confirmation": False}
    if effective is not None:
        return {"row": "T3", "verdict": "Partially supported", "needs_confirmation": True}
    return {"row": "T4", "verdict": "Partially supported", "needs_confirmation": True}


def check(verdict, as_of: datetime.date) -> list[tuple[str, str]]:
    """Findings (code, message) for a verdict's status_facts. Empty when it has none."""
    facts = getattr(verdict, "status_facts", None)
    if facts is None:
        return []
    found = []
    if facts.source_status == "in_effect" and FUTURE_WORDS.search(facts.status_quote) and not (
            facts.effective_date and facts.effective_date <= as_of):
        found.append((
            "future-tense-in-effect",
            "status_facts says in_effect, but the status quote is in the future tense and gives "
            "no date that has arrived. Record source_status announced_future (and the date, if "
            "the page gives one), or quote the sentence that says it already holds."))
    decided = decide(facts.source_status, facts.claim_asserts, facts.effective_date, as_of)
    if facts.decided_by != decided["row"]:
        found.append((
            "status-row-mismatch",
            f"status_facts names row {facts.decided_by}, but its fields fit row "
            f"{decided['row']} (scripts.status_rule). Take the first row that fits."))
    if decided["verdict"] is not None:
        label = verdict.verdict.value if hasattr(verdict.verdict, "value") else str(verdict.verdict)
        if label != decided["verdict"]:
            found.append((
                "status-verdict-mismatch",
                f"Row {decided['row']} gives {decided['verdict']}, not {label}. The status "
                "table decides the verdict; correct the fields if they misread the page, never "
                "the row."))
        elif decided["needs_confirmation"] and verdict.check_status != "needs user confirmation":
            found.append((
                "status-unconfirmed",
                f"Row {decided['row']} needs the user's confirmation: set check_status to "
                "'needs user confirmation' and name the date, or say no date was given."))
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Apply the fact-check status table.")
    parser.add_argument("--status", required=True, choices=STATUSES)
    parser.add_argument("--claim", required=True, choices=CLAIM_ASSERTS, dest="claim_asserts")
    parser.add_argument("--effective", default=None, help="YYYY-MM-DD, if the source gives one")
    parser.add_argument("--as-of", required=True)
    args = parser.parse_args(argv)
    try:
        effective = datetime.date.fromisoformat(args.effective) if args.effective else None
        result = decide(args.status, args.claim_asserts, effective,
                        datetime.date.fromisoformat(args.as_of))
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
