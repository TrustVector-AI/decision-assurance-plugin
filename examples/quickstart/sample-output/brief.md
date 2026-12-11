# CFO brief: example-sprint

> **FAST RUN: the independent re-check was skipped, and no Monte Carlo was run.** Run /assure without --fast before relying on this.

Sources checked on 2026-12-09. Record as of 2026-12-05, owner EXAMPLE Owner. Unattended run: nobody was asked anything and no input was changed.

**This record is the plugin's example template.** Every name, probability, claim and cost in it is a placeholder. The figures are the engine's arithmetic on those placeholders, copied from `cost-roi.md`, `decision.md` and `decision.json`.

## 1. The decision and the ask

- **Decision:** "EXAMPLE: How should the one public-sector sprint be spent?" Option A starts the authorization program; Option B does readiness work only.
- **Recommendation:** B: EXAMPLE Option B: readiness work only. Expected value -132,279 at P50 cost, -142,692 at P80 cost.
- **Best on the numbers, not yet safe to act on:** 0 failed claims, 2 unverifiable claims, 0 claims not checked, 0 unanchored cost lines, 13 red flags.
- Every option has a negative expected value at P50 and at P80 cost. B is the least negative, not a gain.
- **Fact check:** no claim is Contradicted, Outdated or Disputed. Claims C1 and C2 are Unverifiable: both are placeholder text with nothing to check.
- **The ask:** approve no spend on these figures. Ask the record's owner to replace the placeholders with real claims, costs, named owners and written quotes, then run the check again.

## 2. What we know and what we are assuming

| Item | Kind | Source or owner | Date, or who can confirm |
|---|---|---|---|
| No official FedRAMP cost benchmark exists | Checked fact | GAO (`gao-fedramp`); FedRAMP notice NTC-0002 (`fedramp-notices`) | Fetched 2026-12-09 |
| Claims C1, C2 | Unverifiable | None: placeholder text | Waits for the user |
| Sponsor confirmed in writing (U1), p = 0.30 | Assumption | EXAMPLE Owner | EXAMPLE agency contracting officer |
| Customer revenue (A-REV) | Assumption until a signed document exists | EXAMPLE Owner | EXAMPLE sales lead |
| Discount rate 0.10 (A-DR, B-DR) | Assumption | EXAMPLE CFO | EXAMPLE CFO |
| Authorization in month 14 (A-AUTH) | Assumption | EXAMPLE Owner | EXAMPLE program lead |
| Assessment prices from two written quotes (A-QUOTES) | Assumption | EXAMPLE Owner | EXAMPLE procurement lead |

Every owner and confirmer is an "EXAMPLE" label, not a person. Full registers: `cost-roi.md` and `decision.md`.

## 3. Options matrix

| Option | EV P50 / P80 | Full cost P50 / P80 | Vendor and labor at P50 (the P80 share is left out) | Peak / steady FTE | Authorization month | Payback | Downside NPV at P80 cost, and chance |
|---|---|---|---|---|---|---|---|
| A | -2,461,838 / -2,541,539 | 2,912,500 / 3,002,462 | 0 and 0 | 0.0 / 0.0 | 14 | does not pay back within the horizon | -2,660,003, 70% |
| B | -132,279 / -142,692 | 133,333 / 143,830 | 0 and 0 | 0.0 / 0.0 | n/a | does not pay back within the horizon | -142,692, 100% |

Vendor, labor and headcount read 0 because of gaps in the models (section 5), not because the work needs nobody.

## 4. Budget

| Item | Option B (recommended) | Option A (best alternative) |
|---|---|---|
| Total cost, P50 / P80 | 133,333 / 143,830 | 2,912,500 / 3,002,462 |
| One-time / recurring at P50 (their P80 is only a share of the total) | 133,333 / 0 | 827,667 / 2,084,833 |
| Largest elements at the PERT mean | readiness 83,333 | staff 1,016,167; hosting 418,000; assessment 313,333 |
| Year 1, P50 / share of the total P80 | 133,333 / 143,830 | 1,337,667 / 1,378,985 |
| Year 2, P50 / share of the total P80 | 0 / 0 | 731,833 / 754,438 |
| Year 3, P50 / share of the total P80 | 0 / 0 | 843,000 / 869,039 |
| Estimate class and cost range | Class 5: 66,667 to 266,667 | Class 4: 2,038,750 to 4,368,750 |

How the P80 was made, in the cost report's words: "P80 cost adds 0.8416 standard deviations to P50, where a line's standard deviation is (high - low) / 6 and every line is assumed to vary independently of the others." Full tables by element and by year: `cost-roi.md`, WBS table and Budget by year.

## 5. Staffing

Peak FTE 0.0, steady-state FTE 0.0 and FTE-months 0.0 for both options, with no peak month. This is a gap, not a finding: Option A's staff line L07 costs 1,016,167 over the horizon but sets no `fte` (`staff_line_without_fte`), and Option B has no staff line. Neither model says which roles are new hires.

## 6. Build versus buy

Neither model has a build-versus-buy choice group, a vendor line or a managed-boundary fee, so there is no buy case to price and this is not a self-owned against managed decision. No vendor price rests on a written quote held in this run. Option A's two assessment lines cite two written quotes through assumption A-QUOTES (an assumption, placeholder), and the annual line sits outside that assumption's range (`value_outside_assumption_range`).

## 7. ROI

| Scenario | NPV P50 / P80 | Payback at P50 and at P80 | Break-even customers P50 / P80 |
|---|---|---|---|
| B | -132,279 / -142,692 | does not pay back within the horizon | none |
| A, sponsor confirmed | -2,185,422 / -2,265,123 | does not pay back within the horizon | 6 / 6 |
| A, no sponsor | -2,580,302 / -2,660,003 | does not pay back within the horizon | none |

Cost of delay (Option A with a sponsor; the same at P50 and at P80): a 3-month slip loses 42,199 of NPV, a 6-month slip 104,254, a 12-month slip 251,513. Option B has no authorization month, so no delay cost.

## 8. Risk matrix

Neither model lists a risk, so there is no probability, impact, delay or owner to show. Expected risk cost is 0 against a reserve of 200,000 (A) and 30,000 (B). An empty register is not evidence of no risk.

Red flags (13; evidence and fixes in `cost-roi.md`):

- **A:** `contingency_below_class`; `timeline_crosses_deadline` (modelled authorization on 2028-02-05 falls after 7 published FedRAMP deadlines); `staff_line_without_fte`; `value_outside_assumption_range`; `contingency_charged_in_full_at_stop_gate`; `price_basis_unstated`.
- **B:** `no_fips199_categorization`; `boundary_not_stated`; `missing_recurring_costs`; `no_soc2_iso_netting`; `contingency_below_class`; `timeline_not_checkable`; `price_basis_unstated`.

## 9. Decision tree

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

- **Switch point:** none, at P50 or at P80 cost. No probability between 0 and 1 changes the best option. We assume 0.30 today (an assumption).
- **Question worth most:** none. The value of information is 0 for every uncertainty, at P50 and at P80 cost. The only uncertainty is U1, and the record names "EXAMPLE agency contracting officer" as who can confirm it.
- No options are tied. The record has no qualitative criteria.

## 10. Gates

| Gate | When | Owner | Proceed if | Pause if |
|---|---|---|---|---|
| G1 | EXAMPLE next leadership review | EXAMPLE Owner | "EXAMPLE: signed sponsorship letter received by 2027-03-31" | "EXAMPLE: fewer than 2 written assessment quotes in hand by 2027-03-31" |
| Generated by the engine | none | none | ARR forecast above 1,555,612 a year at P50 cost (1,599,641 at P80 cost): above it A has the higher NPV, below it B | none |

Both G1 criteria are measurable by the engine's test, but the date of the review and the owner are placeholders.

## 11. What was verified

- **Verification log:** machine-checked 0; needs user confirmation 2 (C1, C2); assumption 2 (A1, U1).
- There is no official FedRAMP cost benchmark. Its two sources, both fetched on 2026-12-09: GAO-24-106591 (https://www.gao.gov/products/gao-24-106591) and FedRAMP notice NTC-0002 (https://fedramp.gov/notices/0002).
- Not verified: the independent re-check (skipped, `--fast`); every anchored labor rate (no line names a labor category or occupation, so none was re-checked today); the estimate-class ranges and published deadlines, which come from the registry as last verified on 2026-12-05.
