# Skill: cost-roi-verify

## What it does

The cost-roi-verify skill checks a cost model before it reaches a CFO. Every number in
the model must trace to a published rate fetched in this run, a written quote, or an
assumption with a named owner. The skill recomputes cost, NPV, payback and break-even
from your inputs with the cost engine, runs the red-flag checks, scores the estimate on
the GAO Cost Estimating Guide's four characteristics, and writes one report. It never
supplies an input. A number with no anchor and no owner is listed as *Unanchored*, not
repaired. Every report also states that no official FedRAMP cost benchmark exists.

## When Claude uses it

The skill's description, from its frontmatter:

> Check a compliance budget, ROI or staffing estimate against the GAO Cost Estimating
> Guide and published rates. Use when asked, or when drafting or reviewing a compliance
> cost or business case.

You do not need to call the skill by name. Claude loads it on its own when a request
matches that description. The `decision-tree` skill and the `/assure` command also run
it on every cost model a decision record points at. Example requests that would
trigger it:

- "Check the budget in examples/kestrel/costs/program.yaml."
- "Is the staffing estimate in examples/quickstart/costs/A.yaml sound?"
- "Verify the ROI for the EXAMPLE build versus buy case before it goes to finance."

## What you give it

- **A cost model** (YAML), with or without a decision record. Each line has a `wbs`
  element, `low` / `likely` / `high` amounts, timing, and exactly one of
  `anchor: <registry-id>` or `assumption: <id>`. A model also names its
  `discount_rate` assumption, `authorization_month`, `estimate_class`, `revenue[]`,
  `risks[]`, `scenarios[]` and, for build versus buy, `choice_groups[]`.
- **A decision record** (optional), for example `examples/kestrel/decision.yaml`. Give
  it when the model refers to the record's assumptions or uncertainties by id. The
  stage-gate option value needs the record's probability; without a record it is left
  out.
- **Several cost models** for one decision, for example
  `examples/fernhill/costs/A_whole_product.yaml` and `B_federal_edition.yaml`. They are
  verified in one run and reported in one file.
- **Actuals**, later: a real cost, date or revenue figure with the document that
  confirms it. These go to `outcomes.yaml` and feed the track record.

A model with null amounts or null assumption values (validation exit code 3) stops
before any math. The skill lists each null line as *Unanchored* and each null
probability or value as *Missing*, and computes nothing. See
`examples/fernhill/decision.yaml`.

## What you get

All files go to `reports/<decision_id>/` in the folder you started Claude Code from
(the model's `model_id` when there is no record).

| File | What it contains |
| --- | --- |
| `cost-roi.md` | Opens with "Sources checked on YYYY-MM-DD." Then: a five-sentence executive summary for a CIO/CFO (at most 350 words and 47 figures), the no-benchmark statement with two quotes, how the figures were made, the GAO scorecard, the WBS table, the options matrix, budget by year, staffing, estimate class and range, ROI, sensitivity, risk register, red flags, rate checks, assumption register, track record, and a "Managed vs self-owned" part when it applies. |
| `engine.json` | Cost engine output per scenario (`scripts.cost_engine --json`). |
| `compare.json` | One row per scenario (`--compare --json`); the options matrix for build versus buy. |
| `red_flags.json` | Overspend and integrity findings (`scripts.red_flags --json`). |
| `break_even.json` | Break-even ARR between a self-owned and a managed option, when both exist. |
| `option_value.json` | Stage-gate option value, when the scenarios define a gate. |
| `rate_checks.json` | Each anchored rate compared with the fetched figure (`scripts.rate_check`). |
| `track_record.txt` | What `scripts.learn calibration` printed. |
| `fetched/<registry-id>.txt` | The source text fetched for each rate and for the no-benchmark statement. |
| `cost_model.xlsx` | Only if you ask: a workbook with live formulas (`scripts.xlsx_export`). |
| `outcomes.yaml` | Only when you give actuals. |

With several models, each script output carries the model id in its name, for example
`engine-<model_id>.json`.

## How it works

1. Claude reads the lessons this skill has recorded (`scripts.learn brief
   cost-roi-verify`). It applies only
   the lessons you have approved; a proposed lesson waits for you.
2. It validates the model with `schemas.validate cost`. It stops on an invalid model
   and on null inputs.
3. It lists every line and what it rests on. A line with a placeholder owner, a missing
   anchor, a T5 anchor or a vendor price with no quote is *Unanchored*
   (`scripts.summary --unanchored` finds the cases a script can see).
4. For each line anchored to a rate source (`bls-oews`, `gsa-calc`, a cloud price
   list), it fetches the current figure and compares it with `scripts.rate_check`. A
   difference over 20% is flagged as a question for you. Your number is not changed.
5. It sends any regulatory statement inside an assumption to the fact-check skill.
6. It runs `scripts.cost_engine` (per scenario, `--compare`, and `--break-even` or
   `--option-value` when they apply) and `scripts.red_flags`, and saves each output.
   The red-flag checks count a managed-boundary fee as cost: in the contingency
   share, in the total of a scenario that stops at a gate, and among the vendor lines
   without a quote.
7. It scores the estimate Met, Partly met or Not met on Comprehensive,
   Well-documented, Accurate and Credible, with evidence and one fix each.
8. It writes `cost-roi.md`, copying every figure from the script output.
9. It runs `scripts.selfcheck cost`, which checks every figure in the report against
   the saved output, the summary limits, every red flag, and that no P50 stands
   without a P80. It corrects and checks again, twice at most.
10. It logs failed rate fetches with `scripts.learn log`.

Vendor prices are never looked up on a vendor's website. A vendor line rests on a
written quote you hold.

## Guardrails that apply

- **No memory-only facts.** Rates and the no-benchmark statement come from pages fetched in this run.
- **Date everything.** The report opens with the date sources were checked.
- **Quote, don't paraphrase.** Each source is quoted in 25 words or fewer.
- **Assumptions are first-class.** Every assumption needs an owner, basis, range and who can confirm; no gap is filled.
- **Industry sources are context only.** A vendor blog or list price never anchors a cost line.
- **Fail closed.** A failed rate fetch is reported as "rate not re-checked today".
- **Data handling.** Queries name the public dataset and the occupation or labor category on a cost line, and nothing else from your model.

## Related

- [/assure](../commands.md#assure) runs this skill on every cost model in a record.
- [Cost models](../concepts/cost-models.md)
- [Decision records](../concepts/decision-records.md)
- [Sources and tiers](../concepts/sources-and-tiers.md)
- [How the skills learn](../concepts/learning.md)
- [Script reference](../scripts.md): `scripts.cost_engine`, `scripts.red_flags`,
  `scripts.xlsx_export`, `scripts.summary`, `scripts.selfcheck`
- [fact-check](fact-check.md), [decision-tree](decision-tree.md)
- [Walkthroughs](../walkthroughs/README.md)
