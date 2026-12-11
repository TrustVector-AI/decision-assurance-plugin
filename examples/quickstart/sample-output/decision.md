Sources checked on 2026-12-09.

# Decision: EXAMPLE: How should the one public-sector sprint be spent?

Decision `example-sprint`, as of 2026-12-05, owner EXAMPLE Owner.

Values are net present value from the cost models, at P50 and at P80 cost. Probabilities are owned assumptions. A probability that names a source counts as sourced only when a fact-check verdict supports it; otherwise it is marked as not checked.

Cost models read: `costs/A.yaml`, `costs/B.yaml`. Each one needs cost verification.

## What this rests on

Run with `--fast`: the independent re-check was skipped and no Monte Carlo was run. This was an unattended run: nobody was asked anything and nothing in the record was changed.

**The record and both cost models are the plugin's example templates.** Every name, probability, claim and cost in them is labelled "EXAMPLE" and described in the files as a placeholder. The figures below are the engine's arithmetic on those placeholders.

| What | Finding | Options it touches |
| --- | --- | --- |
| Claim C1 | Unverifiable. The text is the template's placeholder and states nothing to check. No page was fetched. | Cannot be tied to an option: the claim says nothing. |
| Claim C2 (high-stakes) | Unverifiable, for the same reason. | Cannot be tied to an option. |
| Contradicted, Outdated or Disputed claims | None. | None. |
| Unanchored cost lines | 0 by the script's test, in both models. Read by hand, every owner and confirmer is an "EXAMPLE" label, not a person. | A and B |
| Red flags, model A | `contingency_below_class`, `timeline_crosses_deadline` (7 published FedRAMP deadlines fall before the modelled authorization in month 14), `staff_line_without_fte`, `value_outside_assumption_range`, `contingency_charged_in_full_at_stop_gate`, `price_basis_unstated` | A |
| Red flags, model B | `no_fips199_categorization`, `boundary_not_stated`, `missing_recurring_costs`, `no_soc2_iso_netting`, `contingency_below_class`, `timeline_not_checkable`, `price_basis_unstated` | B |
| Rate checks | No anchored rate was re-checked today: no line names a labor category or an occupation, and there is no burden assumption. | A and B |
| GAO scorecard | Model A: Partly met on all four characteristics. Model B: Comprehensive is Not met (seven cost elements and every recurring cost are absent); the other three are Partly met. | A and B |
| Probability of U1 | An assumption (0.30), not a sourced figure. Its confirmer is "EXAMPLE agency contracting officer", a placeholder. | A |
| Headcount | Peak and steady-state FTE read 0.0 for both options because the staff line in model A has no `fte` and model B has no staff line. The vendor and labor columns read 0 for the same kind of reason. | A and B |

Both cost models named under "Cost models read" were verified in this run; `cost-roi.md` has the evidence and the fix for each flag. The cost lines, `factcheck.md` and the verification log are in the same folder.

## Recommendation

On expected value, the best option is **B: EXAMPLE Option B: readiness work only** (EV -132,279 at P50 cost, -142,692 at P80 cost).

Every option has a negative expected value at today's probabilities, at P50 and P80 cost. The best option is the least negative, not a gain.

The best option is the same at P50 and at P80 cost: B at both, so the answer does not depend on cost risk. No options are tied.

**Best on the numbers, not yet safe to act on.** Option B wins only because it spends least. Its cost model carries seven red flags and leaves out seven cost elements and every recurring cost, both claims in the record are Unverifiable, and every input is a placeholder. Option A's expected value is weighed down by the same kind of gaps (six red flags, no headcount, an authorization date after 7 published deadlines).

Neither option's expected value crosses zero at any probability of U1, at P50 or at P80 cost (the engine's table under "Where expected value crosses zero" shows "none" for both). On these inputs, "do not pursue" is a live option. Expected value is not a forecast: Option A's downside is an NPV of -2,580,302 at P50 cost and -2,660,003 at P80 cost, with a 70% chance.

## Tree

Expected values and the thick best path in the diagram are at P50 cost.

```mermaid
flowchart LR
    subgraph tree_values["Expected values and best path at P50 cost"]
    direction LR
    D1["D1<br/>EV -132,279"]
    A(("A<br/>EXAMPLE: federal sponsor confirmed in writing<br/>if true: A_yes; if not: A_no<br/>EV -2,461,838"))
    A_yes(["A_yes<br/>-2,185,422"])
    A_no(["A_no<br/>-2,580,302"])
    B(["B<br/>-132,279"])
    D1 -->|"EXAMPLE Option A: start the authorization program"| A
    D1 ==>|"EXAMPLE Option B: readiness work only"| B
    A -->|"p = 0.30"| A_yes
    A -->|"p = 0.70"| A_no
    end
```

## Expected value

| Option | Name | EV at P50 cost | EV at P80 cost | Best |
| --- | --- | --- | --- | --- |
| A | EXAMPLE Option A: start the authorization program | -2,461,838 | -2,541,539 |  |
| B | EXAMPLE Option B: readiness work only | -132,279 | -142,692 | yes |

### Where expected value crosses zero

For each option, the probability at which its expected value changes sign as one uncertainty moves and the others stay as assumed. "none" means it keeps the sign it has now.

| Option | Uncertainty | p now | EV now at P50 cost | Crosses zero at p (P50 cost) | Crosses zero at p (P80 cost) |
| --- | --- | --- | --- | --- | --- |
| A | U1 | 0.30 | -2,461,838 | none | none |
| B | U1 | 0.30 | -132,279 | none | none |

## Options matrix

Full program is the outcome in which the option runs to completion. Downside is the outcome with the lowest NPV, and the chance of landing there.

| Option | EV P50 | Full cost P50 | Full cost P80 | Vendor | Labor | Peak FTE | Steady FTE | Auth. month | Payback | Full NPV P50 | Downside NPV P80 | Chance of downside | Expected risk cost | Cost of 1 month slip |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A | -2,461,838 | 2,912,500 | 3,002,462 | 0 | 0 | 0.0 | 0.0 | 14 | none | -2,185,422 | -2,660,003 | 70% | 0 | 17,376 |
| B | -132,279 | 133,333 | 143,830 | 0 | 0 | 0.0 | 0.0 | n/a | none | -132,279 | -142,692 | 100% | 0 | n/a |

### Outcomes behind each option

| Option | Outcome | Probability | Cost P50 | Cost P80 | NPV P50 | NPV P80 | Peak FTE |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A | EXAMPLE: sponsor confirmed; full program and all revenue | 30% | 2,912,500 | 3,002,462 | -2,185,422 | -2,265,123 | 0.0 |
| A | EXAMPLE: no sponsor; full program cost and no revenue | 70% | 2,912,500 | 3,002,462 | -2,580,302 | -2,660,003 | 0.0 |
| B | All lines and all revenue. | 100% | 133,333 | 143,830 | -132,279 | -142,692 | 0.0 |

## Value of information

What it would be worth to know each answer before deciding, highest first.

| Rank | Uncertainty | p now | Basis | Value at P50 | Value at P80 | Who can confirm | Evidence needed |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | U1: EXAMPLE: federal sponsor confirmed in writing | 0.30 | assumption | 0 | 0 | EXAMPLE agency contracting officer | EXAMPLE signed sponsorship letter or funded requirement |

No question changes the choice: the value of information is 0 for every uncertainty, at P50 and at P80 cost.

Value of information is a ceiling: here it says that no answer about U1 is worth paying for, because Option A loses to Option B whether or not the sponsor confirms. If a question is asked all the same, U1 is the only one listed, and the record names "EXAMPLE agency contracting officer" as the one who can confirm it, with a signed sponsorship letter or funded requirement as evidence. That name is a placeholder.

## Switch points

No probability between 0 and 1 changes the best option.

U1 is assumed at 0.30 today. There is no switch point at P50 cost and none at P80 cost: B stays best at every probability of a confirmed sponsor.

## Gate criteria

| Gate | When | Owner | Kind | Criterion | Measurable | Issues |
| --- | --- | --- | --- | --- | --- | --- |
| G1 | EXAMPLE next leadership review | EXAMPLE Owner | proceed_if | EXAMPLE: signed sponsorship letter received by 2027-03-31 | yes |  |
| G1 | EXAMPLE next leadership review | EXAMPLE Owner | pause_if | EXAMPLE: fewer than 2 written assessment quotes in hand by 2027-03-31 | yes |  |
| generated | | | proceed_if | ARR forecast above 1,555,612 a year at P50 cost (1,599,641 at P80 cost): above it A has the higher NPV, below it B | yes |  |

The generated criterion is the break-even between the two options. Revenue in both models is replaced by a flat annual recurring revenue X: X / 12 each month from each option's own authorization month to the end of the horizon, with no stage probability and no ramp. An option whose model has no revenue lines sells nothing and is given none. Each option keeps its own costs, fee and unit economics. X is found by bisection where the two NPVs are equal, after a scan of the range for a change of sign. The search ran from 0 to 300,246,199 a year (100 times the larger of the two options' P80 cost with no revenue). Cumulative cost at P50: no crossover in horizon; at P80: no crossover in horizon.

Gate criteria that are not measurable or not owned: none by the engine's test. The gate's date, owner and wording are placeholders ("EXAMPLE next leadership review", "EXAMPLE Owner"), so no real person owns a criterion yet. They are shown as the record gives them and were not rewritten.

## Assumption register

Every uncertainty and assumption in the record. All are placeholders by their own labels.

| Id | Text | Value | Owner | Basis | Range | Who can confirm |
| --- | --- | --- | --- | --- | --- | --- |
| U1 | EXAMPLE: federal sponsor confirmed in writing | p = 0.30 | EXAMPLE Owner | assumption | not given | EXAMPLE agency contracting officer (evidence: EXAMPLE signed sponsorship letter or funded requirement) |
| A1 | EXAMPLE assumption: replace with a stated judgment. | none | EXAMPLE Owner | EXAMPLE basis: where the judgment comes from. | low to high | EXAMPLE person who can confirm |

The cost models' own assumptions (discount rate, authorization month, hosting, tooling, quotes, revenue and the rest) are in the assumption registers of `cost-roi.md`.
