Sources checked on 2026-12-09.

# Decision: EXAMPLE: Should we stand up an authorized federal environment on customer intent alone, and if so how?

Decision `example-build-vs-buy`, as of 2026-12-05, owner EXAMPLE Owner.

Values are net present value from the cost models, at P50 and at P80 cost. Probabilities are owned assumptions. A probability that names a source counts as sourced only when a fact-check verdict supports it; otherwise it is marked as not checked.

Cost models read: `costs/program.yaml`, `costs/defer.yaml`. Each one needs cost verification.

## What this rests on

- **The record is the plugin's EXAMPLE template.** Every name, owner, probability, claim and cost is marked EXAMPLE by its author, and the file says to replace all of it before a real run. The figures below are the engine's arithmetic on those placeholders. Touches every option.
- **Claims Unverifiable: C1 and C2.** Both are placeholder text that states nothing to check (see `factcheck.md`). No claim came back Contradicted, Outdated or Disputed. Touches options A, B and C, whose authorization path and dates are not stated as claims at all.
- **Unanchored lines: none by the script's test.** But every assumption owner and confirmer is a placeholder ("EXAMPLE Owner", "EXAMPLE CFO"), no labor rate could be re-checked against BLS or GSA today, and the vendor lines IMG-V (options B and C) and PLAT (option C) each rest on one stated quote.
- **Red flags in `costs/program.yaml`** (full text in `cost-roi.md`):
  - revenue_before_authorization: options A and B. Revenue is entered from month 10 but authorization is modelled for month 16; the engine counts it from month 16.
  - contingency_charged_in_full_at_stop_gate: options A, B and C. Each no-sponsor outcome is charged the whole reserve although it stops after month 6. Those outcomes carry 65% of each option's expected value, so the expected values of A, B and C, the switch point and the value of information all move with this convention.
  - deadline_cleared_by_assumption: options A, B and C. The modelled authorization dates fall after published FedRAMP deadlines, cleared only by assumption P-REWORK, whose owner is a placeholder.
  - price_basis_unstated: options A, B and C. The model states no price year and does not say whether its 10% discount rate (assumption P-DR) is real or nominal.
- **Red flags in `costs/defer.yaml`:** none. Option D's value of 0 rests on assumption D-OPP, that waiting costs nothing beyond the revenue not pursued.
- **The probability of U1 (0.35) is an assumption**, with a placeholder owner and confirmer. Touches options A, B and C.
- **Cost models verified:** both models under "Cost models read" were verified in `cost-roi.md`.

## Recommendation

On expected value, the best option is **D: EXAMPLE: do not pursue now; revisit at the next gate** (EV 0 at P50 cost, 0 at P80 cost).

The best option is the same at P50 and at P80 cost: D, with an expected value of 0 at both. Option D is "do not pursue now". Every active option has a negative expected value at today's probability: A -914,004 at P50 cost and -1,032,201 at P80; B -833,607 and -952,360; C -885,942 and -1,037,396. The zero-crossing table below gives the probability at which each turns positive. Expected value is not a forecast: for A, B and C the downside is the no-sponsor outcome, with a 65% chance, shown in the options matrix.

D wins on placeholder numbers. It is the template's answer, not a finding about a real program.

## Tree

Expected values and the thick best path in the diagram are at P50 cost.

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

## Expected value

| Option | Name | EV at P50 cost | EV at P80 cost | Best |
| --- | --- | --- | --- | --- |
| A | EXAMPLE: self-hosted environment, in-house hardened images | -914,004 | -1,032,201 |  |
| B | EXAMPLE: self-hosted environment, vendor hardened images | -833,607 | -952,360 |  |
| C | EXAMPLE: third-party authorization platform, vendor hardened images | -885,942 | -1,037,396 |  |
| D | EXAMPLE: do not pursue now; revisit at the next gate | 0 | 0 | yes |

### Where expected value crosses zero

For each option, the probability at which its expected value changes sign as one uncertainty moves and the others stay as assumed. "none" means it keeps the sign it has now.

| Option | Uncertainty | p now | EV now at P50 cost | Crosses zero at p (P50 cost) | Crosses zero at p (P80 cost) |
| --- | --- | --- | --- | --- | --- |
| A | U1 | 0.35 | -914,004 | 0.550 (positive above) | 0.581 (positive above) |
| B | U1 | 0.35 | -833,607 | 0.530 (positive above) | 0.559 (positive above) |
| C | U1 | 0.35 | -885,942 | 0.510 (positive above) | 0.543 (positive above) |
| D | U1 | 0.35 | 0 | none | none |

## Options matrix

Full program is the outcome in which the option runs to completion. Downside is the outcome with the lowest NPV, and the chance of landing there.

| Option | EV P50 | Full cost P50 | Full cost P80 | Vendor | Labor | Peak FTE | Steady FTE | Auth. month | Payback | Full NPV P50 | Downside NPV P80 | Chance of downside | Expected risk cost | Cost of 1 month slip |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A | -914,004 | 9,449,583 | 9,657,351 | 0 | 5,383,583 | 9.5 | 5.5 | 16 | 42 | 2,051,007 | -2,599,017 | 65% | 148,833 | 281,355 |
| B | -833,607 | 9,296,883 | 9,506,916 | 609,667 | 4,621,217 | 8.7 | 4.7 | 16 | 42 | 2,180,197 | -2,544,752 | 65% | 128,333 | 281,355 |
| C | -885,942 | 10,893,300 | 11,215,674 | 5,083,833 | 2,500,800 | 4.7 | 2.7 | 10 | 37 | 2,721,903 | -2,917,721 | 65% | 69,167 | 284,048 |
| D | 0 | 0 | 0 | 0 | 0 | 0.0 | 0.0 | n/a | never negative | 0 | 0 | 100% | 0 | n/a |

### Outcomes behind each option

| Option | Outcome | Probability | Cost P50 | Cost P80 | NPV P50 | NPV P80 | Peak FTE |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A | EXAMPLE: self-hosted, in-house images, sponsor confirmed | 35% | 9,449,583 | 9,657,351 | 2,051,007 | 1,877,601 | 9.5 |
| A | EXAMPLE: self-hosted, in-house images, no sponsor; stopped at the month 6 gate | 65% | 2,548,917 | 2,638,737 | -2,510,549 | -2,599,017 | 9.5 |
| B | EXAMPLE: self-hosted, vendor images, sponsor confirmed | 35% | 9,296,883 | 9,506,916 | 2,180,197 | 2,004,940 | 8.7 |
| B | EXAMPLE: self-hosted, vendor images, no sponsor; stopped at the month 6 gate | 65% | 2,493,417 | 2,583,075 | -2,456,424 | -2,544,752 | 8.7 |
| C | EXAMPLE: third-party platform, vendor images, sponsor confirmed | 35% | 10,893,300 | 11,215,674 | 2,721,903 | 2,454,637 | 4.7 |
| C | EXAMPLE: third-party platform, vendor images, no sponsor; stopped at the month 6 gate | 65% | 2,868,833 | 2,959,193 | -2,828,628 | -2,917,721 | 4.7 |
| D | EXAMPLE: no program spend; revisit at the next gate | 100% | 0 | 0 | 0 | 0 | 0.0 |

## Value of information

What it would be worth to know each answer before deciding, highest first.

| Rank | Uncertainty | p now | Basis | Value at P50 | Value at P80 | Who can confirm | Evidence needed |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | U1: EXAMPLE: a federal sponsor confirms in writing (today there is intent only) | 0.35 | assumption | 952,666 | 859,123 | EXAMPLE agency contracting officer | EXAMPLE signed sponsorship letter or funded requirement |

Ask this first: whether the federal sponsor will confirm in writing (U1). The record names "EXAMPLE agency contracting officer" as who can confirm, a placeholder, and the evidence needed as a signed sponsorship letter or funded requirement. A perfect answer is worth at most 952,666 at P50 cost and 859,123 at P80 cost; that is a ceiling, and asking is not worth more than that.

## Switch points

Read each row as the probability rises: the first option is best below the switch point, the second above it.

| Cost level | Uncertainty | p now | Best option changes | At p = |
| --- | --- | --- | --- | --- |
| P50 | U1 | 0.35 | D to C | 0.510 |
| P80 | U1 | 0.35 | D to C | 0.543 |

The assumed probability of U1 is 0.35, below both switch points. D stays best until the probability rises above 0.510 at P50 cost, or 0.543 at P80 cost; above that, C is best.

## Gate criteria

| Gate | When | Owner | Kind | Criterion | Measurable | Issues |
| --- | --- | --- | --- | --- | --- | --- |
| G1 | EXAMPLE month 6 leadership review | EXAMPLE Owner | proceed_if | EXAMPLE: signed sponsorship letter received by 2027-06-05 | yes |  |
| G1 | EXAMPLE month 6 leadership review | EXAMPLE Owner | proceed_if | EXAMPLE: 2 written assessment quotes and 1 written platform quote on file | yes |  |
| G1 | EXAMPLE month 6 leadership review | EXAMPLE Owner | pause_if | EXAMPLE: no signed sponsorship letter by 2027-06-05 | yes |  |

All three criteria are measurable and owned by the engine's test. The gate's owner and timing are placeholders. The engine generated no break-even criterion: the record has four options with cost models, not two.

## Assumption register

Every owner and confirmer is an EXAMPLE placeholder; none was filled in by the tool.

| Where | Id | Text | Owner | Basis | Range | Value | Who can confirm |
| --- | --- | --- | --- | --- | --- | --- | --- |
| decision.yaml | U1 | EXAMPLE: a federal sponsor confirms in writing (today there is intent only) | EXAMPLE Owner | assumption | not given | p = 0.35 | EXAMPLE agency contracting officer |
| decision.yaml | A1 | EXAMPLE: customer intent converts to a written sponsorship within two quarters | EXAMPLE Owner | EXAMPLE: two conversations with the agency program office | 0.2 to 0.5 | 0.35 | EXAMPLE agency contracting officer |
| costs/program.yaml | P-DR | EXAMPLE: company hurdle rate used as the discount rate | EXAMPLE CFO | EXAMPLE: finance policy | 0.08 to 0.12 | 0.1 | EXAMPLE CFO |
| costs/program.yaml | P-AUTH | EXAMPLE: authorization in month 16 on the self-hosted path | EXAMPLE Owner | EXAMPLE: program plan | 14 to 22 | 16 | EXAMPLE program lead |
| costs/program.yaml | P-PLATFORM-TIME | EXAMPLE: the platform path reaches authorization 6 months sooner | EXAMPLE Owner | EXAMPLE: vendor's written schedule; not independently confirmed | -9 to -2 | -6 | EXAMPLE platform vendor reference customer |
| costs/program.yaml | P-FIPS | EXAMPLE: FIPS 199 categorization is Moderate | EXAMPLE Owner | EXAMPLE: draft categorization worksheet | Low to Moderate | not stated | EXAMPLE security lead |
| costs/program.yaml | P-BOUNDARY | EXAMPLE: boundary covers the federal subset of the product only | EXAMPLE Owner | EXAMPLE: draft boundary diagram | federal subset to federal subset plus shared services | not stated | EXAMPLE architect |
| costs/program.yaml | P-SOC2 | EXAMPLE: existing SOC 2 evidence is netted against the control gap | EXAMPLE Owner | EXAMPLE: control mapping | 0.2 to 0.4 | 0.3 | EXAMPLE compliance lead |
| costs/program.yaml | P-REWORK | EXAMPLE: published deadlines inside the timeline are reviewed and rework is priced in contingency | EXAMPLE Owner | EXAMPLE: deadline review against the source registry | 0 to 200000 | not stated | EXAMPLE program lead |
| costs/program.yaml | P-IMG-QUOTE | EXAMPLE: hardened image subscription, from one written quote | EXAMPLE Owner | EXAMPLE: written quote on file | 8000 to 14000 | not stated | EXAMPLE procurement lead |
| costs/program.yaml | P-PLAT-QUOTE | EXAMPLE: platform fee, from one written quote | EXAMPLE Owner | EXAMPLE: written quote on file | 60000 to 95000 | not stated | EXAMPLE procurement lead |
| costs/program.yaml | P-HOSTING | EXAMPLE: federal hosting delta per month | EXAMPLE Owner | EXAMPLE: provider price list comparison | 8000 to 20000 | not stated | EXAMPLE infrastructure lead |
| costs/program.yaml | P-TOOLING | EXAMPLE: tooling cost per month | EXAMPLE Owner | EXAMPLE: vendor quotes | 5000 to 10000 | not stated | EXAMPLE security lead |
| costs/program.yaml | P-QUOTES | EXAMPLE: assessment costs from two written quotes | EXAMPLE Owner | EXAMPLE: two written quotes on file | 80000 to 300000 | not stated | EXAMPLE procurement lead |
| costs/program.yaml | P-CONMON | EXAMPLE: continuous monitoring effort per month | EXAMPLE Owner | EXAMPLE: derived from tooling and staff lines | 4000 to 9000 | not stated | EXAMPLE security lead |
| costs/program.yaml | P-GTM | EXAMPLE: go-to-market effort per month | EXAMPLE Owner | EXAMPLE: sales plan | 3000 to 8000 | not stated | EXAMPLE sales lead |
| costs/program.yaml | P-OPP | EXAMPLE: roadmap work displaced | EXAMPLE Owner | EXAMPLE: engineering weeks diverted | 0 to 120000 | not stated | EXAMPLE product lead |
| costs/program.yaml | P-CONT | EXAMPLE: contingency reserve sized to estimate class 4 | EXAMPLE Owner | EXAMPLE: a little over 20% of base cost | 1400000 to 2300000 | not stated | EXAMPLE CFO |
| costs/program.yaml | P-REV | EXAMPLE: pipeline value and stage probabilities | EXAMPLE Owner | EXAMPLE: CRM pipeline review | 0.1 to 0.6 | not stated | EXAMPLE sales lead |
| costs/program.yaml | P-RISK | EXAMPLE: risk probabilities and impacts | EXAMPLE Owner | EXAMPLE: risk workshop | 0.1 to 0.5 | not stated | EXAMPLE program lead |
| costs/defer.yaml | D-DR | EXAMPLE: company hurdle rate used as the discount rate | EXAMPLE CFO | EXAMPLE: finance policy | 0.08 to 0.12 | 0.1 | EXAMPLE CFO |
| costs/defer.yaml | D-OPP | EXAMPLE: waiting costs nothing beyond the revenue not pursued | EXAMPLE Owner | EXAMPLE: no committed federal pipeline today | 0 to 0 | 0 | EXAMPLE sales lead |
