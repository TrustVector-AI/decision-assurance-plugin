# Walkthrough: a full decision check

> **Fictional example.** Kestrel Systems is invented ([PERSONAS.md](../../PERSONAS.md)),
> and every name, probability, price and vendor in its record is a placeholder marked
> EXAMPLE. The figures show how the method works. They are not benchmarks.

**Shows:** a complete `/assure` run: fact check, cost and ROI check, expected value,
the switch point, the question worth asking first, and the CFO brief.

## The situation

A state-government customer of Kestrel's says a federal agency is interested. No
agency has committed. Leadership must decide whether to stand up an authorized federal
environment now, and how:

| Option | |
| --- | --- |
| A | Self-hosted environment, hardened images built in-house |
| B | Self-hosted environment, hardened images bought from a vendor |
| C | Third-party authorization platform, vendor images |
| D | Do not pursue now; revisit at the next gate |

The record is [`examples/kestrel/decision.yaml`](../../examples/kestrel/decision.yaml).
Options A, B and C share one cost model, `costs/program.yaml`, which uses *choice
groups* (build or buy the images; self-host or use a platform). Option D has its own,
`costs/defer.yaml`. The one uncertainty that matters is U1: a federal sponsor confirms
in writing, assumed at 35%.

## Run it

```text
/decision-assurance:assure /full/path/to/examples/kestrel/decision.yaml
```

Without `--fast`, every numeric, date or high-stakes claim whose verdict rests on a
fetched page is re-checked independently. In this run no verdict rested on a page,
so no re-check was sent. Monte Carlo runs only when you ask for it; this run did not
include it.

## What happened, step by step

1. **Validation.** The record and both cost models passed.
2. **Fact check.** Both claims are placeholders, so both are *Unverifiable*.
3. **Cost and ROI check.** Every cost line has a registry anchor or an owned
   assumption, so nothing is *Unanchored*. The red-flag scan found six problems.
4. **Decision tree.** The engine computed each option's expected value at P50 and P80
   cost, the value of knowing U1, and the switch point.
5. **Summary and brief.** Assembled only from the reports above, then self-checked:
   every figure in them must be one the engine produced.

## The answer

From [`summary.md`](../../examples/kestrel/sample-output/summary.md):

| Option | Expected value at P50 cost | at P80 cost |
| --- | ---: | ---: |
| A: self-host, in-house images | -914,004 | -1,032,201 |
| B: self-host, bought images | -833,607 | -952,360 |
| C: third-party platform | -885,942 | -1,037,396 |
| **D: do not pursue now** | **0** | **0** |

**Recommendation: D.** At a 35% chance of a sponsor, every option that spends money
loses on average. Option D spends nothing, so the options matrix shows its payback as
"never negative": its cash position never goes below zero, and there is no month in
which it pays back.

The summary adds **"Best on the numbers, not yet safe to act on"**, because two claims
are unverifiable and six red flags are open. It also names the best option that
spends, B: 9,296,883 at P50 cost to 9,506,916 at P80, a peak of 8.7 FTE,
authorization in month 16, and a 65% chance of an NPV of -2,544,752.

## What would change the answer

- **Switch point.** Option C becomes the best choice if the chance of a sponsor rises
  above 0.51 at P50 cost (0.54 at P80). Today it is assumed to be 0.35. So the
  decision turns on one number, and the report says how far off it can be.
- **Ask first.** A certain answer on U1 is worth up to 952,666 at P50 cost (859,123 at
  P80). The report names who can answer (the agency contracting officer) and what
  evidence counts (a signed sponsorship letter or a funded requirement). If asking
  costs less than that, ask before deciding.

## Red flags

Three kinds, from [`cost-roi.md`](../../examples/kestrel/sample-output/cost-roi.md):

- **Revenue before authorization.** Revenue lines start in month 10; authorization on
  options A and B is modelled for month 16. The engine counts revenue from month 16
  and flags the mismatch.
- **Contingency charged in full at a stop gate.** A scenario that stops after month 6
  is still charged the whole reserve, which makes the "no sponsor" outcomes look worse
  than they are.
- **Deadlines cleared only by an assumption.** The modelled authorization date falls
  after published FedRAMP deadlines, and only one assumption in the model says the
  program can still proceed.

Two more things the run reported rather than hid. No labor rate was re-checked that
day: the two wage-data pages (BLS) served only the tables index with no wage figure,
and the GSA pricing page returned no rate data, so the report says "rate not
re-checked today" for every anchored labor line. And the sponsor probability is
written twice in the record (U1 and assumption A1) without a link, so the two could
drift apart.

## The CFO brief

[`brief.md`](../../examples/kestrel/sample-output/brief.md) is the document for
leadership: the ask, what is known against what is assumed, the options matrix, budget
by element and year, staffing, build versus buy, ROI, the risk matrix, the tree,
gates, and a note of what was verified. It is capped at 1,500 words,
and every figure in it is copied from the reports or the cost engine's saved output,
never recomputed.

## Files

[`examples/kestrel/sample-output/`](../../examples/kestrel/sample-output/):
`summary.md`, `brief.md`, `decision.md`, `cost-roi.md`, `factcheck.md`,
`decision.json`, `factcheck.json`. Each report is dated "Sources checked on
2026-12-09", the day of the run. The cost engine's saved output and the fetched pages
are left out of the repository.
