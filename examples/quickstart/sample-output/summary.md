# Decision assurance summary: EXAMPLE: How should the one public-sector sprint be spent?

> **FAST RUN: the independent re-check was skipped, and no Monte Carlo was run.** High-stakes verdicts below were not re-verified by a second agent. Run /assure without --fast before relying on this.

Sources checked on 2026-12-09. Decision `example-sprint`, as of 2026-12-05, owner EXAMPLE Owner.

## Recommendation

**B: EXAMPLE Option B: readiness work only.** Expected value -132,279 at P50 cost, -142,692 at P80 cost.
Every option has a negative expected value at today's probabilities (at P50 and P80 cost): the best is the least negative, not a gain. A stays negative at every probability; B stays negative at every probability.
Full program (B): cost 133,333 (P50) to 143,830 (P80), peak 0.0 FTE, authorization in month n/a. Downside: 100% chance of NPV -142,692.
Other options (EV at P50 / P80): A -2,461,838 / -2,541,539.
**Best on the numbers, not yet safe to act on:** 0 failed claims, 2 unverifiable claims, 0 claims not checked, 0 unanchored cost lines, 13 red flags.

## Ask first

- No question changes the choice: the value of information is 0 for every uncertainty, at P50 and at P80 cost.

## Claims that failed

- None Contradicted, Outdated or Disputed.
- Unverifiable: C1, C2.

## Unanchored cost lines

- None. Every line has a registry anchor or an owned assumption.

## Red flags

- `A` **contingency_below_class**: Contingency is 7.4% of base cost; estimate class 4 runs at least 20% above the point estimate.
- `A` **timeline_crosses_deadline**: Modelled authorization (2028-02-05, month 14) falls after 7 published deadline(s): 2027-01-01: All new applications for FedRAMP Rev5 Certification must follow the Consolidated Rules for 2026 (registry source fedramp-dea…
- `A` **staff_line_without_fte**: Staff line(s) with no fte: L07 (1,016,166.67 over the horizon at the PERT mean).
- `A` **value_outside_assumption_range**: Value(s) outside the range of the assumption they cite: line L06 low 80,000, likely 100,000 against [150,000, 300,000] of assumption A-QUOTES.
- `A` **contingency_charged_in_full_at_stop_gate**: [scenario stop_at_gate] A stopped scenario is charged the whole reserve: stops after month 6 of 36 but is charged one-time contingency line L11 in full: 200,000 at the PERT mean, 25.1% of this scenario's P50 cost of 797…
- `A` **price_basis_unstated**: The price basis is not stated: price_year and rate_basis are missing, so it is not known what year's dollars the amounts are in or whether discount rate 0.1 (assumption A-DR) is real or nominal.
- …and 7 more in `cost-roi.md`.

## Verification log

- machine-checked: 0
- needs user confirmation: 2 (C1, C2)
- assumption: 2 (A1, U1)

Detail: `factcheck.md`, `cost-roi.md`, `decision.md` in this folder.
