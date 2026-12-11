# CFO brief: EXAMPLE build versus buy (`example-build-vs-buy`)

Sources checked on 2026-12-09. Record as of 2026-12-05. Amounts in USD.

**Every input in this record is an EXAMPLE placeholder. The figures are the engine's arithmetic on placeholders, not an estimate of a real program.**

## 1. The decision and the ask

Whether to stand up an authorized federal environment on customer intent alone, and how: **A** self-hosted with in-house images, **B** self-hosted with vendor images, **C** a third-party platform, or **D** do not pursue now.

**Recommendation: D, do not pursue now; revisit at the next gate.** Expected value 0 at P50 cost and 0 at P80 cost. A, B and C each have a negative expected value at the assumed 0.35 chance of a written sponsor.

**Best on the numbers, not yet safe to act on:** 0 failed claims, 2 unverifiable claims, 0 claims not checked, 0 unanchored cost lines, 7 red flags.

No claim is Contradicted, Outdated or Disputed. Both claims (C1, C2) are placeholder text and Unverifiable.

**Ask:** approve no program spend now. Before gate G1, replace the placeholders with real owners, quotes and claims, get the sponsor's answer in writing, and run the check again.

## 2. What we know and what we are assuming

| Item | Status | Source or owner | Who can confirm |
| --- | --- | --- | --- |
| No official FedRAMP cost benchmark | Checked 2026-12-09 | GAO-24-106591; FedRAMP NTC-0002 | n/a |
| Claims C1, C2 | Unverifiable | placeholder text | record owner |
| Sponsor confirms in writing, p = 0.35 (U1, A1) | Assumption: intent only, no signed document | EXAMPLE Owner | EXAMPLE agency contracting officer |
| Pipeline and stage probabilities (P-REV) | Assumption | EXAMPLE Owner | EXAMPLE sales lead |
| Authorization in month 16 (P-AUTH) | Assumption | EXAMPLE Owner | EXAMPLE program lead |
| Platform 6 months sooner (P-PLATFORM-TIME) | Assumption | EXAMPLE Owner | EXAMPLE platform vendor reference customer |
| Discount rate 0.1 (P-DR) | Assumption | EXAMPLE CFO | EXAMPLE CFO |
| Labor rates | Not re-checked today | BLS, GSA anchors | n/a |

Every owner and confirmer is a placeholder.

## 3. Options matrix

From `decision.md`. Vendor and labor at P80 are shares of the total P80, not P80 percentiles.

| Option | EV P50 | EV P80 | Full cost P50 | Full cost P80 | Vendor P50 / share of total P80 | Labor P50 / share of total P80 | Peak / steady FTE | Auth. month | Payback month | Downside NPV at P80 | Chance |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A | -914,004 | -1,032,201 | 9,449,583 | 9,657,351 | 0 / 0 | 5,383,583 / 5,501,952 | 9.5 / 5.5 | 16 | 42 | -2,599,017 | 65% |
| B | -833,607 | -952,360 | 9,296,883 | 9,506,916 | 609,667 / 623,440 | 4,621,217 / 4,725,618 | 8.7 / 4.7 | 16 | 42 | -2,544,752 | 65% |
| C | -885,942 | -1,037,396 | 10,893,300 | 11,215,674 | 5,083,833 / 5,234,283 | 2,500,800 / 2,574,808 | 4.7 / 2.7 | 10 | 37 | -2,917,721 | 65% |
| D | 0 | 0 | 0 | 0 | 0 / 0 | 0 / 0 | 0.0 / 0.0 | n/a | never negative | 0 | 100% |

## 4. Budget

**D (recommended):** 0 at P50 and 0 at P80 in every year; estimate class 5.

**B (best option that spends), if a sponsor confirms (assumption):** 9,296,883 at P50 and 9,506,916 at P80. At P50, 2,603,667 is one-time and 6,693,217 recurring; their shares of the total P80 are 2,662,488 and 6,844,428. Largest lines at their PERT mean: SRE staff 2,570,750, reserve 1,700,000, GRC staff 1,319,500, hosting 722,000, vendor images 609,667. Full table: `cost-roi.md`, "WBS table".

| Year | Cost P50 | Cost P80 (share of total P80) | Revenue (assumption) |
| --- | --- | --- | --- |
| 1 | 3,586,783 | 3,667,815 | 0 |
| 2 | 1,334,900 | 1,365,058 | 1,575,000 |
| 3 | 1,458,400 | 1,491,348 | 3,675,000 |
| 4 | 1,458,400 | 1,491,348 | 4,200,000 |
| 5 | 1,458,400 | 1,491,348 | 4,200,000 |

If no sponsor confirms and B stops at month 6: 2,493,417 at P50, 2,583,075 at P80.

Estimate class 4: B's full cost ranges from 6,507,818 to 13,945,325 at the wide edges. How the P80 was made, in the cost report's words: "P80 cost adds 0.8416 standard deviations to P50, where a line's standard deviation is (high - low) / 6 and every line is assumed to vary independently of the others." If lines sharing a basis moved together, B's cost would be 9,576,243: a what-if, not the P80.

## 5. Staffing

B: peak 8.7 FTE in month 6, steady state 4.7 FTE, 304.3 FTE-months (engineering 36.0, staff 268.3). D: none. The model's assumptions do not say which roles are new hires.

## 6. Build versus buy

- **Images (A against B).** Buying lowers full cost from 9,449,583 to 9,296,883 at P50 (9,657,351 to 9,506,916 at P80) and peak headcount from 9.5 to 8.7. Authorization stays at month 16. It removes the patching risk RK2. The fee rests on 1 stated written quote.
- **Environment (B against C).** The platform raises full cost to 10,893,300 at P50 and 11,215,674 at P80, moves 5,083,833 at P50 to vendors, cuts peak headcount to 4.7 and brings authorization to month 10. That date is the vendor's schedule, an assumption "not independently confirmed". With a sponsor its NPV is 2,721,903 at P50 and 2,454,637 at P80; without one, -2,828,628 and -2,917,721. The platform fee rests on 1 stated written quote; assessments on 2.
- **Managed against self-owned.** The fee is a flat monthly line (low 60,000, likely 75,000, high 95,000), with no revenue share or minimum. Margin per tenant, break-even ARR, cost to leave and its stress-case NPV are not modelled or not computed: `cost-roi.md`, "Managed vs self-owned".

The cost file's header says none of its numbers is a vendor price.

## 7. ROI

- **D:** NPV 0 at P50 and 0 at P80; never cash-negative, so no payback month.
- **B with a sponsor:** NPV 2,180,197 at P50 and 2,004,940 at P80; payback in month 42 at both; break-even 1 customer.
- **B without a sponsor:** NPV -2,456,424 at P50 and -2,544,752 at P80; does not pay back within the horizon.
- **Delay (B), NPV lost:** 3 months 854,122 at P50 and 853,728 at P80; 6 months 1,688,133 and 1,687,373; 12 months 3,234,546 and 3,232,729.

## 8. Risk matrix

| Risk | Probability | Impact (PERT mean) | Delay, months | Owner |
| --- | --- | --- | --- | --- |
| RK1 self-hosted build overruns | 0.4 | 266,667 | 3.0 | EXAMPLE engineering lead |
| RK2 in-house images fail a scan gate | 0.3 | 68,333 | 1.0 | EXAMPLE security lead |
| RK3 platform fee rises at renewal | 0.3 | 158,333 | none | EXAMPLE procurement lead |
| RK4 second round of remediation | 0.25 | 86,667 | 2.0 | EXAMPLE security lead |

B: expected risk cost 128,333 against a reserve of 1,700,000 at P50 (its share of the total P80 is 1,738,406).

Red flags (7, all in the program model; full text in `cost-roi.md`):

- revenue_before_authorization (A, B): revenue entered from month 10, authorization modelled for month 16.
- contingency_charged_in_full_at_stop_gate (A, B, C): each stopped outcome carries the whole reserve, so the expected values, switch point and value of information move with this convention.
- deadline_cleared_by_assumption (A, B, C): authorization falls after published FedRAMP deadlines, cleared only by assumption P-REWORK.
- price_basis_unstated (A, B, C): the model does not say what year's dollars it uses or whether its 10% discount rate is real or nominal.

## 9. Decision tree

```mermaid
flowchart LR
    subgraph tree_values["Expected values and best path at P50 cost"]
    direction LR
    D1["D1<br/>EV 0"]
    A(("A<br/>EXAMPLE: a federal sponsor confirms in writing (today there is intent only)<br/>if true: A_yes; if not: A_no<br/>EV -914,004"))
    A_yes(["A_yes<br/>2,051,007"])
    A_no(["A_no<br/>-2,510,549"])
    B(("B<br/>EXAMPLE: a federal sponsor confirms in writing (today there is intent only)<br/>if true: B_yes; if not: B_no<br/>EV -833,607"))
    B_yes(["B_yes<br/>2,180,197"])
    B_no(["B_no<br/>-2,456,424"])
    C(("C<br/>EXAMPLE: a federal sponsor confirms in writing (today there is intent only)<br/>if true: C_yes; if not: C_no<br/>EV -885,942"))
    C_yes(["C_yes<br/>2,721,903"])
    C_no(["C_no<br/>-2,828,628"])
    D(["D<br/>0"])
    D1 -->|"EXAMPLE: self-hosted environment, in-house hardened images"| A
    D1 -->|"EXAMPLE: self-hosted environment, vendor hardened images"| B
    D1 -->|"EXAMPLE: third-party authorization platform, vendor hardened images"| C
    D1 ==>|"EXAMPLE: do not pursue now; revisit at the next gate"| D
    A -->|"p = 0.35"| A_yes
    A -->|"p = 0.65"| A_no
    B -->|"p = 0.35"| B_yes
    B -->|"p = 0.65"| B_no
    C -->|"p = 0.35"| C_yes
    C -->|"p = 0.65"| C_no
    end
```

We proceed (with C) if the chance of a confirmed sponsor is above 0.510 at P50 cost, or 0.543 at P80 cost; we assume 0.35 today. No options tie. The record has no qualitative criteria.

The question worth most: will the sponsor confirm in writing (U1)? An answer is worth up to 952,666 at P50 cost and 859,123 at P80 cost. Ask the "EXAMPLE agency contracting officer" (a placeholder) for a signed sponsorship letter or funded requirement.

## 10. Gates

G1, "EXAMPLE month 6 leadership review", owner EXAMPLE Owner.

- Proceed if: signed sponsorship letter received by 2027-06-05; 2 written assessment quotes and 1 written platform quote on file.
- Pause if: no signed sponsorship letter by 2027-06-05.

## 11. What was verified

Verification log: machine-checked 0; needs user confirmation 2 (C1, C2); assumption 2 (A1, U1). No independent re-check ran: neither claim had a fetched page to re-check.

No official FedRAMP cost benchmark exists. GAO: "data on actual costs were limited." (GAO-24-106591, https://www.gao.gov/products/gao-24-106591). FedRAMP NTC-0002: the cost-reporting proposal "will not be finalized or implemented by FedRAMP." (https://www.fedramp.gov/notices/0002). Both fetched 2026-12-09.
