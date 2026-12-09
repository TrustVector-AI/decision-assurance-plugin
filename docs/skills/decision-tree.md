# Skill: decision-tree

## What it does

The decision-tree skill takes one decision record and returns, for each option, its
expected value at P50 and P80 cost, what it costs and needs in each outcome, what each
open question is worth answering (value of information), and the probability at which
the best option changes (switch point). The arithmetic is done by
`scripts.decision_tree`. Before the engine runs, the skill fact-checks the record's
claims and verifies every cost model it reads, so an expected value never rests on an
unchecked claim or an unowned number without saying so.

## When Claude uses it

The skill's description, from its frontmatter:

> Compare options for a compliance decision by expected value, value of information and
> switch points. Use when choosing what to do, prioritising compliance work, or
> deciding build vs buy.

You do not need to call the skill by name. Claude loads it on its own when a request
matches that description. The `/assure` command runs it as its main step. Example
requests that would trigger it:

- "Which option in examples/kestrel/decision.yaml should we choose?"
- "What would change the answer for examples/quickstart/decision.yaml?"
- "Build or buy for the EXAMPLE federal environment: which question should we answer
  first?"

## What you give it

A decision record (YAML). The skill reads:

- `options[]`: `id`, `name`, and `cost_ref`, the path of the option's cost model.
- `uncertainties[]`: `id`, `name`, `p`, `basis` (`assumption` or
  `source:<registry-id>`), `owner`, `who_can_confirm`, `evidence_needed`.
- `tree[]`: one `decision` root whose children are option ids, `chance` nodes that name
  an uncertainty, and `terminal` nodes with `payoff_ref: <cost model>#<scenario>`.
- `claims[]` and `assumptions[]`, passed to the fact check.
- `gates[]`: `proceed_if` and `pause_if` criteria, each checked for whether it is
  measurable and owned.
- `qualitative_criteria[]` (optional): 1 to 5 scores per option, each with an evidence
  note and an owner. Shown beside expected value, never added to it.
- The cost models each option and terminal points at.

Rules the validator enforces: probabilities at a chance node sum to 1; in a chance node
the first child is the outcome whose probability is the uncertainty's `p`; an
uncertainty appears at most once on any path and has the same probabilities wherever
it is used.

A record with null inputs (validation exit code 3), such as
`examples/fernhill/decision.yaml`, gets a fact check only. No cost, NPV or expected
value is computed.

## What you get

All files go to `reports/<decision_id>/` in the folder you started Claude Code from.

| File | What it contains |
| --- | --- |
| `decision.md` | Opens with "Sources checked on YYYY-MM-DD." Then: What this rests on (failed claims, Unanchored lines, red flags, by option), Recommendation at P50 and P80 cost, the tree as a Mermaid diagram, the expected value table with Qualitative criteria and any Tension note, the options matrix, value of information ranked with who can confirm each, switch points, gate criteria, and the assumption register. |
| `decision.json` | The engine result, with a hash of the record and of every cost model it read. |
| `stopped.md` | Only when the run stops: the date, each problem in the validator's or engine's own words, and the steps not run. No figures. |
| `factcheck.md`, `factcheck.json` | From the [fact-check](fact-check.md) step. |
| `cost-roi.md` and its script output | From the [cost-roi-verify](cost-roi-verify.md) step. |

## How it works

1. Claude reads the lessons this skill has recorded (`scripts.learn brief
   decision-tree`). It applies only
   the lessons you have approved; a proposed lesson waits for you.
2. It validates the record with `schemas.validate decision` and checks that every
   `cost_ref` and `payoff_ref` points at a file that exists inside the record's
   folder (a path that is absolute or leaves the folder stops the run and the file is
   not read). If an uncertainty and an
   assumption give two values for one probability, it stops and asks the owner which
   is meant.
3. It runs the fact-check skill on the claims, including any probability whose basis
   names a source.
4. It runs the cost-roi-verify skill once on each distinct cost model.
5. It runs `scripts.decision_tree <record> --out <the full path of reports/<decision_id>>`, after the fact
   check has written `factcheck.json`. A validation failure stops the run. No
   probability is edited to make it sum.
6. It reads the result against steps 3 and 4. An option that wins on expected value but
   rests on a failed claim, an Unanchored line or a red flag is reported as "best on
   the numbers, not yet safe to act on".
7. On a tie it names every tied option and recommends none. When every option is
   negative it says the best is the least negative and quotes each zero crossing.
8. It finishes `decision.md` with the sections listed above, keeping everything the
   engine wrote.
9. It runs `scripts.selfcheck decision`, which checks every figure, the recommended
   option, ties, P50/P80 disagreement and failed claims against the engine output. It
   corrects and checks again, twice at most.
10. It tells you, in order: anything that stopped or undermines the result; the
    recommended option with its expected value at P50 and P80; the question worth the
    most to answer and who can answer it; the switch point.

How to read the result: expected value is a probability-weighted average, not a
forecast, so the downside and its probability are shown beside it. Value of
information is a ceiling on what a perfect answer is worth. A probability is your
assumption unless its basis names a registry source and the fact check supported it.

## Guardrails that apply

- **Assumptions are first-class.** Probabilities and payoffs are yours; the tool never fills a null.
- **No memory-only facts.** A sourced probability counts only when the fact check supported it.
- **Fail closed.** A record that does not validate stops the run, with `stopped.md`.
- **Date everything.** `decision.md` opens with the date sources were checked.
- **AI disclosure ready.** The assumption register and verification log carry into the report.
- **Data handling.** Nothing from the record goes into the learning log, and nothing goes into a search query except the public names of the providers, services and occupations it lists.

## Related

- [/assure](../commands.md#assure) runs this skill, then writes the summary and the CFO brief.
- [Decision records](../concepts/decision-records.md)
- [Cost models](../concepts/cost-models.md)
- [Verdicts](../concepts/verdicts.md)
- [How the skills learn](../concepts/learning.md)
- [Script reference](../scripts.md): `scripts.decision_tree`, `scripts.summary`,
  `scripts.selfcheck`
- [fact-check](fact-check.md), [cost-roi-verify](cost-roi-verify.md)
- [Walkthroughs](../walkthroughs/README.md)
