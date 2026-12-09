# Walkthrough: quickstart

> **Placeholders only.** Every name, number and claim in this record is marked
> EXAMPLE. The run shows the shape of the output, not a real result.

**Shows:** the smallest complete record, a fast run, and what each report is for.

## The record

[`examples/quickstart/decision.yaml`](../../examples/quickstart/decision.yaml) asks how
one sprint should be spent. It has:

- two options, A (start the authorization program) and B (readiness work only), each
  with a cost model under `costs/`;
- one uncertainty, U1 (a federal sponsor confirms in writing), with `p: 0.30`;
- a small tree: option A's payoff depends on U1, option B's does not;
- two placeholder claims.

Check it before running, from the plugin folder:

```bash
uv run python -m schemas.validate decision examples/quickstart/decision.yaml
```

## Run it

From a working folder of your own:

```text
/decision-assurance:assure /full/path/to/examples/quickstart/decision.yaml --fast
```

`--fast` skips the independent re-check. (Monte Carlo runs only when you ask for it,
and never in a fast run.) The summary and the brief then open with a **FAST RUN**
banner saying the re-check was skipped and no Monte Carlo was run, and the
fact-check, cost and decision reports each carry a fast-run note.

## What came back

From [`summary.md`](../../examples/quickstart/sample-output/summary.md):

- **Recommendation: option B**, with expected value -132,279 at P50 cost and -142,692
  at P80 cost, against -2,461,838 and -2,541,539 for option A.
- **Every option has a negative expected value**, at P50 and at P80 cost, so B is the
  least negative, not a gain. The summary says so.
- **"Best on the numbers, not yet safe to act on"**, because of what the result rests
  on: 0 failed claims, 2 unverifiable claims, 0 claims not checked, 0 unanchored cost
  lines and 11 red flags.
- **Claims:** both are *Unverifiable*: they are placeholder text with nothing to
  check, so no page was fetched for them.
- **Red flags: 11.** For example, option A's authorization month falls after
  published FedRAMP deadlines, both contingencies are below what their estimate class
  needs, and a staff line has no FTE.
- **Ask first:** nothing. The summary says no question changes the choice: the value
  of information is 0 for every uncertainty, at P50 and at P80 cost.
- **Verification log:** 0 machine-checked, 2 waiting on the user (C1, C2), and 2
  assumptions (A1, U1).

Every report in the sample is dated "Sources checked on 2026-12-09", the day of the
run; the record's own date (`as_of`) is 2026-12-05. None of them carries a
**Self-check problems** block: the self-checks found nothing left to report. When a
check still lists something after two corrections, the skill puts that block at the
top of the report and changes no figure to make the check pass.

## The files

| File | Read it for |
| --- | --- |
| [`summary.md`](../../examples/quickstart/sample-output/summary.md) | The one-page answer |
| [`brief.md`](../../examples/quickstart/sample-output/brief.md) | The CFO brief: options matrix, budget, staffing, ROI, risks, gates |
| [`factcheck.md`](../../examples/quickstart/sample-output/factcheck.md) | Each claim's verdict and the verification log |
| [`cost-roi.md`](../../examples/quickstart/sample-output/cost-roi.md) | Each cost line's anchor or assumption, red flags, the GAO scorecard |
| [`decision.md`](../../examples/quickstart/sample-output/decision.md) | Expected value, the tree, value of information, switch points, gates |

`factcheck.json` and `decision.json` hold the same results as data.

## Next

Copy the folder, replace every EXAMPLE value with your own, and run it without
`--fast`. Or read the [Kestrel walkthrough](kestrel-full-assure.md) for a fuller record.
