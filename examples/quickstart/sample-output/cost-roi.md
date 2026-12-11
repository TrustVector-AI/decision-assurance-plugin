Sources checked on 2026-12-09.

# Cost and ROI check: example-sprint

Two cost models were verified in one run: `costs/A.yaml` (model A, Option A) and `costs/B.yaml` (model B, Option B). Run with `--fast`: no Monte Carlo was run. This was an unattended run: nobody was asked anything and no input was changed.

**Both models are the plugin's example templates.** Each file says of itself that every number is a placeholder and none is a benchmark. The engine's arithmetic below is correct for those placeholders; it says nothing about a real program.

## Executive summary for a CIO/CFO

This is the plugin's example record, so every input is a placeholder: the choice is between Option A, starting the authorization program (a class 4 estimate), and Option B, readiness work only (a class 5 estimate), over 36 months. Option A costs 2,912,500 at P50 and 3,002,462 at P80, of which 827,667 is one-time and 2,084,833 recurring at P50 (a P80 split would only be a share of the total), and Option B costs 133,333 at P50 and 143,830 at P80, all one-time; both models report peak and steady-state headcount of 0, because the staff line in A carries no FTE count and B has no staff line. With the sponsor confirmed, Option A's NPV is -2,185,422 at P50 and -2,265,123 at P80, without one it is -2,580,302 and -2,660,003, and Option B's is -132,279 at P50 and -142,692 at P80; neither option pays back within the horizon at P50 or P80, and Option A breaks even at 6 customers at both levels. The inputs that move Option A most are the hosting line (an NPV swing of 338,804, assumption A-HOSTING), the staff line (287,258) and the stage probability of the first revenue line (322,223, assumption A-REV), all owned by "EXAMPLE Owner", which is a placeholder and not a person. No line is Unanchored by the script's test, but 13 red flags were raised across the two models, the modelled authorization in month 14 falls after 7 published FedRAMP deadlines, and no anchored rate could be re-checked because no line names an occupation or labor category; before money is committed the placeholders must be replaced with real figures, named owners and written quotes, and those flags answered.

## The no-benchmark statement

There is no official FedRAMP cost benchmark. GAO found that data on actual costs were limited and that estimates varied widely (registry: `gao-fedramp`). FedRAMP proposed that providers report assessment costs, then said the proposal will not be finalized or implemented (registry: `fedramp-notices`, NTC-0002). Every cost in these models is therefore a published rate, a written quote, or an assumption with a named owner.

| Source | Tier | URL | Quote | Source version | Retrieved |
|---|---|---|---|---|---|
| `gao-fedramp` | T4 | https://www.gao.gov/products/gao-24-106591 | "Some cost estimates are available and widely varied, but actual costs are unclear" | "GAO-24-106591 Published: Jan 18, 2024. Publicly Released: Jan 18, 2024." | 2026-12-09 |
| `fedramp-notices` | T3 | https://fedramp.gov/notices/0002 | "will not be finalized or implemented by FedRAMP" | "NTC-0002 published at Wed, 18 Feb 2026 17:01:00 GMT" | 2026-12-09 |

- Both pages were fetched in this run and each was asked for twice. The fetch tool answered with excerpts, not the whole page, so each quote is limited to words that both saved replies give (`fetched/` and `fetched/second/`). For the notice, the first reply to the page paraphrased the body; the words quoted are in the reply for the notice's Markdown file on the same site (https://www.fedramp.gov/notices/markdown/NTC-0002.md) and in the second reply for the page.
- `registry_check` reports pinned quotes missing for both entries. Neither page was read in full, and the other pages of `fedramp-notices` were not fetched, so this is not evidence that a source changed.

## Model A (Option A: start the authorization program)

### How the figures were made

- P50 cost is the sum of the PERT means of the cost lines, (low + 4 x likely + high) / 6 per unit.
- P80 cost adds 0.8416 standard deviations to P50, where a line's standard deviation is (high - low) / 6 and every line is assumed to vary independently of the others.
- Low and high are treated as the bounds of each line's range, not as its 10th and 90th percentiles.
- Lines that share an anchor or an assumption are still treated as independent, which makes the P80 narrower than it would be if they moved together.
- Shared-basis groups: lines L02 and L07 share `anchor:bls-oews`; lines L05 and L06 share `assumption:A-QUOTES`.
- What-if only, never the P80: if the lines in each group moved together, the full program's cost P80 would be 3,014,503 and the stopped scenario's 832,193.

### Scorecard (GAO four characteristics)

The four characteristics are from GAO-20-195G (registry: `gao-cost-guide`), as the plugin's reference describes them. That source was not fetched in this run.

| Characteristic | Score | Evidence | Fix |
|---|---|---|---|
| Comprehensive | Partly met | All ten WBS elements and the recurring lines are present. The staff line L07 has no `fte`, so headcount and labor spend read 0. No risk register. | Set `fte` on L07 and add the risks. |
| Well-documented | Partly met | Every line names an anchor or an assumption with all four fields filled. Every owner and confirmer is an "EXAMPLE" label, not a person. Line L06 sits outside the range of the assumption it cites. The anchored lines name no labor category or occupation, and there is no burden assumption. | Replace the placeholders with named owners; hold the two written quotes on file; name the labor category on each anchored line. |
| Accurate | Partly met | The engine reproduces the arithmetic. No anchored rate was re-checked today (see Rate checks). No assumption embeds a regulatory statement, so nothing was routed to the fact check. | Name the occupations and a burden multiplier so the rates can be compared. |
| Credible | Partly met | Three-point ranges, a tornado and both cost levels are present. Contingency is 7.4% of base cost against at least 20% for class 4. With no risks listed, expected risk cost is 0. The largest lines have no cross-check. | Raise the reserve or tighten the class with evidence; add the risk register; cross-check the staff and hosting lines. |

### WBS table

| Line | Element | Timing | Total at the PERT mean | Rests on |
|---|---|---|---|---|
| L01 | readiness | one-time | 83,333 | anchor `gsa-calc` |
| L02 | engineering | one-time | 276,000 | anchor `bls-oews` |
| L03 | hosting_delta | recurring | 418,000 | assumption A-HOSTING, EXAMPLE Owner |
| L04 | tooling | recurring | 243,667 | assumption A-TOOLING, EXAMPLE Owner |
| L05 | assessment (initial) | one-time | 208,333 | assumption A-QUOTES, EXAMPLE Owner; 2 quotes stated |
| L06 | assessment (annual) | recurring | 105,000 | assumption A-QUOTES, EXAMPLE Owner; 2 quotes stated; outside the assumption's range |
| L07 | staff | recurring | 1,016,167 | anchor `bls-oews`; no `fte` |
| L08 | conmon | recurring | 141,833 | assumption A-CONMON, EXAMPLE Owner |
| L09 | gtm | recurring | 160,167 | assumption A-GTM, EXAMPLE Owner |
| L10 | opportunity_cost | one-time | 60,000 | assumption A-OPP, EXAMPLE Owner |
| L11 | contingency | one-time | 200,000 | assumption A-CONT, EXAMPLE Owner |

Unanchored lines: 0 by `scripts.summary --unanchored`. That script did not treat "EXAMPLE Owner" as a placeholder owner. Read by hand, no line in this model has a real owner behind it.

### Options matrix

The model has no build-versus-buy choice groups. The engine's comparison of its three scenarios:

| Scenario | Auth. month | Cost P50 | Cost P80 | Vendor P50 / share of total P80 | Labor P50 / share of total P80 | Peak FTE | Steady FTE | NPV P50 | NPV P80 | Payback month P50 / P80 | Expected risk cost | Cost of 1 month slip P50 / P80 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| npv_if_U1 | 14 | 2,912,500 | 3,002,462 | 0 / 0 | 0 / 0 | 0.0 | 0.0 | -2,185,422 | -2,265,123 | none / none | 0 | 17,376 / 17,376 |
| npv_if_not_U1 | 14 | 2,912,500 | 3,002,462 | 0 / 0 | 0 / 0 | 0.0 | 0.0 | -2,580,302 | -2,660,003 | none / none | 0 | 0 / 0 |
| stop_at_gate | 14 | 797,333 | 829,222 | 0 / 0 | 0 / 0 | 0.0 | 0.0 | -783,291 | -814,618 | none / none | 0 | 0 / 0 |

Vendor and labor read 0 because no line sets `vendor` and the staff line has no `fte`.

### Budget by year

Scenario npv_if_U1 (sponsor confirmed):

| Year | Cost P50 | Cost, share of the total P80 | One-time P50 | Recurring P50 | Revenue | Net P50 | Net, share of the total P80 | FTE-months |
|---|---|---|---|---|---|---|---|---|
| 1 | 1,337,667 | 1,378,985 | 827,667 | 510,000 | 0 | -1,337,667 | -1,378,985 | 0.0 |
| 2 | 731,833 | 754,438 | 0 | 731,833 | 145,833 | -586,000 | -608,605 | 0.0 |
| 3 | 843,000 | 869,039 | 0 | 843,000 | 345,833 | -497,167 | -523,205 | 0.0 |

Scenario npv_if_not_U1 has the same costs and no revenue, so each year's net is the year's cost with a minus sign.

Scenario stop_at_gate (stopped after month 6):

| Year | Cost P50 | Cost, share of the total P80 | One-time P50 | Recurring P50 | Revenue | Net P50 | Net, share of the total P80 | FTE-months |
|---|---|---|---|---|---|---|---|---|
| 1 | 797,333 | 829,222 | 619,333 | 178,000 | 0 | -797,333 | -829,222 | 0.0 |
| 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0.0 |
| 3 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0.0 |

### Staffing

Peak FTE 0.0 (no peak month), steady-state FTE 0.0, FTE-months 0.0, and no FTE-months by element. This is an artefact, not a finding: line L07 costs 1,016,167 over the horizon and sets a quantity of 2, but has no `fte`, so the engine counts no people (`staff_line_without_fte`). The model says nothing about which roles are new hires.

### Estimate class and range

Class 4 ("Boundary drafted, gap list rough"), as the model states. Ranges are from AACE RP 18R-97, Table 1, as held in the registry (`aace-18r97`, last verified 2026-12-05; access is restricted and it was not fetched in this run). The class is the owner's choice; nothing in the model shows why it fits.

| Scenario | Cost at the wide edges (-30%, +50%) | Cost at the narrow edges (-15%, +20%) | NPV at the wide edges |
|---|---|---|---|
| npv_if_U1 | 2,038,750 to 4,368,750 | 2,475,625 to 3,495,000 | -3,475,573 to -1,411,332 |
| npv_if_not_U1 | 2,038,750 to 4,368,750 | 2,475,625 to 3,495,000 | -3,870,453 to -1,806,211 |
| stop_at_gate | 558,133 to 1,196,000 | 677,733 to 956,800 | -1,174,937 to -548,304 |

### ROI

| Scenario | NPV P50 | NPV P80 | Payback at P50 and at P80 | Break-even customers P50 / P80 | Revenue lines counted |
|---|---|---|---|---|---|
| npv_if_U1 | -2,185,422 | -2,265,123 | does not pay back within the horizon | 6 / 6 | R1, R2 (stated in the scenario); risk-adjusted revenue 491,667 |
| npv_if_not_U1 | -2,580,302 | -2,660,003 | does not pay back within the horizon | none | none (stated in the scenario) |
| stop_at_gate | -783,291 | -814,618 | does not pay back within the horizon | none | none (stated in the scenario) |

- Discount rate 10.00%, from assumption A-DR (owner: EXAMPLE CFO). Authorization in month 14, from assumption A-AUTH (owner: EXAMPLE Owner).
- **Published deadlines before the modelled authorization.** Authorization is modelled for 2028-02-05 (month 14). `timeline_crosses_deadline` lists 7 published dates that fall before it, and no assumption clears them: 2027-01-01 (new Rev5 applications must follow the Consolidated Rules for 2026); 2027-01-26, 2027-03-26, 2027-04-26 and 2027-05-26 (NTC-0020 Rev5 closeout dates); 2027-06-11 (no new Rev5 applications accepted); 2028-02-01 (all grace periods expire). These come from the registry's deadline list, read on an earlier day; they were not re-fetched in this run.
- **Cost of slip** (npv_if_U1; the same at P50 and at P80): a 3-month slip loses 42,199 of NPV (14,066 per month); a 6-month slip loses 104,254 (17,376 per month); a 12-month slip loses 251,513 (20,959 per month). The other two scenarios have no revenue, so a slip costs them 0.
- **Stage-gate option value** (probability of a confirmed sponsor 0.30, from U1 in the decision record, an assumption): committing the full program now is worth -2,461,838 at P50 and -2,541,539 at P80; funding to the gate and then stopping or carrying on is worth -783,291 at P50 and -814,618 at P80; the option value is 1,678,547 at P50 and 1,726,921 at P80. Stopping at the gate beats carrying on whether or not the sponsor confirms, because Option A's NPV is negative either way. The engine's method: "Option value = NPV(fund to the gate, then stop or carry on) minus NPV(commit the full program now). Funding to the gate takes, for each outcome, the better of stopping at the gate and carrying on: p x max(stop, favourable) + (1 - p) x max(stop, unfavourable). It assumes the gate settles the uncertainty and charges nothing for the wait itself."
- **The stopped scenario carries the whole reserve.** stop_at_gate stops after month 6 and is still charged the reserve line L11 in full: 200,000, which is 25.1% of that scenario's cost. Its NPV and the option value above are smaller because of it.

### Sensitivity

Tornado, scenario npv_if_U1 (cost lines only; no reserve line is in the top five):

| Line | Element | NPV swing, low to high |
|---|---|---|
| L03 | hosting_delta | 338,804 |
| L07 | staff | 287,258 |
| L04 | tooling | 146,051 |
| L02 | engineering | 141,731 |
| L05 | assessment | 138,547 |

Assumptions the tornado leaves out, each across its owner's range:

| Input | Range | NPV swing | Assumption, owner |
|---|---|---|---|
| Stage probability, R1 | 0.1 to 0.6 | 322,223 | A-REV, EXAMPLE Owner |
| Stage probability, R2 | 0.1 to 0.6 | 145,313 | A-REV, EXAMPLE Owner |
| Authorization month | 12 to 20 | 104,254 | A-AUTH, EXAMPLE Owner |
| Discount rate | 0.08 to 0.12 | 82,607 | A-DR, EXAMPLE CFO |

Inputs with no numeric range from their owner: none.

### Risk register

The model lists no risks. Expected risk cost is 0 and expected delay is 0 months, against a reserve of 200,000. That is an empty register, not a finding that the program has no risk.

### Red flags

Overspend and integrity checks, as `scripts.red_flags` printed them:

| Flag | Evidence | Fix |
|---|---|---|
| `contingency_below_class` | Contingency is 7.4% of base cost; estimate class 4 runs at least 20% above the point estimate. | Raise contingency to at least 20% of base cost, or move the estimate to a tighter class with the evidence that class needs. |
| `timeline_crosses_deadline` | Modelled authorization (2028-02-05, month 14) falls after 7 published deadlines, listed under ROI above. | Confirm which of these milestones apply to this program, then either bring the plan inside them or price the rework risk in an owned assumption tagged "deadline_rework_risk". |
| `staff_line_without_fte` | Staff line with no fte: L07 (1,016,166.67 over the horizon at the PERT mean). | Set fte on each staff line. Without it the line adds cost but counts as 0 people in peak and steady-state headcount, FTE-months and labor spend. |
| `value_outside_assumption_range` | Line L06 low 80,000, likely 100,000 against the range 150,000 to 300,000 of assumption A-QUOTES. | Either the value or the assumption's range is wrong. Ask the assumption's owner which, and correct it; if the range describes something else, cite an assumption that covers this value. |
| `contingency_charged_in_full_at_stop_gate` | Scenario stop_at_gate stops after month 6 of 36 but is charged the one-time reserve line L11 in full: 200,000 at the PERT mean, 25.1% of this scenario's cost of 797,333.33. | Split the reserve into a line that starts before the gate and one that starts after it, or state in an owned assumption that the full reserve is committed at the start. |
| `price_basis_unstated` | The price basis is not stated: price_year and rate_basis are missing, so it is not known what year's dollars the amounts are in or whether discount rate 0.1 (assumption A-DR) is real or nominal. | State price_year (the year whose dollars the amounts are in) and rate_basis (real or nominal) on the cost model, from the owner of the discount-rate assumption. The GAO Cost Estimating Guide and OMB Circular A-94 require the price year, and a real rate for constant dollars or a nominal rate for inflated dollars. Do not pick one to clear this flag. |

The registry loaded, so the deadline and anchor checks ran.

### Rate checks

| Line | Anchor | Owner's rate (likely) | Fetched figure | Result |
|---|---|---|---|---|
| L01 | `gsa-calc` | 200 USD per contractor hour | none | rate not re-checked today |
| L02 | `bls-oews` | 15,000 USD per engineer-month | none | rate not re-checked today |
| L07 | `bls-oews` | 15,000 USD per FTE-month | none | rate not re-checked today |

No rate was fetched, and no fetch failed. The lines are placeholders ("EXAMPLE: ...") and name no labor category and no occupation, so there is no published figure to look up without choosing one for the owner. The model also has no burden assumption, which an OEWS wage needs before it can be compared with a loaded monthly rate: it is listed here as missing.

### Assumption register

| Id | Text | Owner | Basis | Range | Who can confirm |
|---|---|---|---|---|---|
| A-DR | EXAMPLE: company hurdle rate used as the discount rate (value 0.10) | EXAMPLE CFO | EXAMPLE: finance policy | 0.08 to 0.12 | EXAMPLE CFO |
| A-AUTH | EXAMPLE: authorization granted in month 14 | EXAMPLE Owner | EXAMPLE: program plan | 12 to 20 | EXAMPLE program lead |
| A-FIPS | EXAMPLE: FIPS 199 categorization is Moderate | EXAMPLE Owner | EXAMPLE: draft categorization worksheet | Low to Moderate | EXAMPLE security lead |
| A-BOUNDARY | EXAMPLE: boundary covers the federal subset of the product only | EXAMPLE Owner | EXAMPLE: draft boundary diagram | federal subset to federal subset plus shared services | EXAMPLE architect |
| A-SOC2 | EXAMPLE: existing SOC 2 evidence is netted against the control gap (value 0.3) | EXAMPLE Owner | EXAMPLE: control mapping | 0.2 to 0.4 | EXAMPLE compliance lead |
| A-HOSTING | EXAMPLE: federal hosting delta per month | EXAMPLE Owner | EXAMPLE: provider price list comparison | 8,000 to 20,000 | EXAMPLE infrastructure lead |
| A-TOOLING | EXAMPLE: tooling cost per month | EXAMPLE Owner | EXAMPLE: vendor quotes | 5,000 to 10,000 | EXAMPLE security lead |
| A-QUOTES | EXAMPLE: assessment cost from two written quotes | EXAMPLE Owner | EXAMPLE: two written quotes on file | 150,000 to 300,000 | EXAMPLE procurement lead |
| A-CONMON | EXAMPLE: continuous monitoring effort per month | EXAMPLE Owner | EXAMPLE: derived from tooling and staff lines | 4,000 to 9,000 | EXAMPLE security lead |
| A-GTM | EXAMPLE: go-to-market effort per month | EXAMPLE Owner | EXAMPLE: sales plan | 3,000 to 8,000 | EXAMPLE sales lead |
| A-OPP | EXAMPLE: roadmap work displaced | EXAMPLE Owner | EXAMPLE: engineering weeks diverted | 0 to 120,000 | EXAMPLE product lead |
| A-CONT | EXAMPLE: contingency reserve | EXAMPLE Owner | EXAMPLE: sized to estimate class 4 | 150,000 to 250,000 | EXAMPLE CFO |
| A-REV | EXAMPLE: pipeline value and stage probabilities | EXAMPLE Owner | EXAMPLE: CRM pipeline review | 0.1 to 0.6 | EXAMPLE sales lead |

Revenue is an assumption, not a commitment: both revenue lines hang on the sponsor uncertainty U1 and on authorization.

### Track record

Track record: no actual outcomes are recorded yet, so forecast accuracy is unmeasured. Record actuals in reports/<decision_id>/outcomes.yaml.

### Managed vs self-owned

Not applicable: the model has no managed-boundary fee line, no contingent exit-cost line and no unit-economics block, and the decision does not compare a self-owned boundary with a managed one.

## Model B (Option B: readiness work only)

### How the figures were made

- P50 cost is the sum of the PERT means of the cost lines, (low + 4 x likely + high) / 6 per unit.
- P80 cost adds 0.8416 standard deviations to P50, where a line's standard deviation is (high - low) / 6 and every line is assumed to vary independently of the others.
- Low and high are treated as the bounds of each line's range, not as its 10th and 90th percentiles.
- Lines that share an anchor or an assumption are still treated as independent, which makes the P80 narrower than it would be if they moved together.
- Shared-basis groups: none.

### Scorecard (GAO four characteristics)

| Characteristic | Score | Evidence | Fix |
|---|---|---|---|
| Comprehensive | Not met | Seven WBS elements are absent: engineering, hosting_delta, tooling, assessment, staff, conmon, gtm. No recurring line (`missing_recurring_costs`). | Enter each element that is truly zero as a zero line with an owned assumption that says why. |
| Well-documented | Partly met | Each line names an anchor or an assumption with all four fields filled, but every owner is an "EXAMPLE" label. No assumption states the categorization, the boundary or the netting of existing evidence. | Replace the placeholders; add the three tagged assumptions. |
| Accurate | Partly met | The engine reproduces the arithmetic. The one anchored rate was not re-checked today. | Name the labor category on line L01. |
| Credible | Partly met | Three-point ranges and both cost levels are present. Contingency is 29.0% of base cost against at least 30% for class 5. The timeline cannot be checked. | Raise the reserve; set an authorization month if the option has one. |

### WBS table

| Line | Element | Timing | Total at the PERT mean | Rests on |
|---|---|---|---|---|
| L01 | readiness | one-time | 83,333 | anchor `gsa-calc` |
| L02 | opportunity_cost | one-time | 20,000 | assumption B-OPP, EXAMPLE Owner |
| L03 | contingency | one-time | 30,000 | assumption B-CONT, EXAMPLE Owner |

Unanchored lines: 0 by the script's test, with the same caveat as model A: no owner is a real person.

### Options matrix

No choice groups. The engine's one scenario:

| Scenario | Auth. month | Cost P50 | Cost P80 | Vendor P50 / share of total P80 | Labor P50 / share of total P80 | Peak FTE | Steady FTE | NPV P50 | NPV P80 | Payback month P50 / P80 | Expected risk cost | Cost of 1 month slip P50 / P80 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| base | n/a | 133,333 | 143,830 | 0 / 0 | 0 / 0 | 0.0 | 0.0 | -132,279 | -142,692 | none / none | 0 | n/a |

### Budget by year

| Year | Cost P50 | Cost, share of the total P80 | One-time P50 | Recurring P50 | Revenue | Net P50 | Net, share of the total P80 | FTE-months |
|---|---|---|---|---|---|---|---|---|
| 1 | 133,333 | 143,830 | 133,333 | 0 | 0 | -133,333 | -143,830 | 0.0 |
| 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0.0 |
| 3 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0.0 |

### Staffing

Peak FTE 0.0, steady-state FTE 0.0, FTE-months 0.0. The model has no staff line. It says nothing about new hires.

### Estimate class and range

Class 5 ("Concept, no boundary defined"), as the model states. Cost at the wide edges (-50%, +100%) is 66,667 to 266,667, and at the narrow edges (-20%, +30%) 106,667 to 173,333. NPV at the wide edges is -264,557 to -66,139.

### ROI

NPV is -132,279 at P50 and -142,692 at P80. Payback at P50 and at P80: does not pay back within the horizon. Break-even customers: none. The model has no revenue lines; the scenario did not state its revenue and every line was counted by default, which here is none. Discount rate 10.00%, from assumption B-DR (owner: EXAMPLE CFO). There is no authorization month, so there is no slip cost and no gate, and no option value was computed.

### Sensitivity

| Line | Element | NPV swing, low to high |
|---|---|---|
| L01 | readiness | 59,525 |
| L02 | opportunity_cost | 39,684 |

The reserve line is left out of the tornado. The discount rate across its owner's range (0.08 to 0.12, B-DR, EXAMPLE CFO) swings NPV by 401. Inputs with no numeric range: none.

### Risk register

The model lists no risks. Expected risk cost is 0 against a reserve of 30,000.

### Red flags

| Flag | Evidence | Fix |
|---|---|---|
| `no_fips199_categorization` | No assumption is tagged "fips199_categorization", so the impact level behind the estimate is not stated. | Add an owned assumption stating the categorization (Low, Moderate or High) and tag it. Do not default to High. |
| `boundary_not_stated` | No assumption is tagged "boundary_scope", so the estimate does not say what is inside the authorization boundary. | Add an owned assumption describing the boundary and tag it. |
| `missing_recurring_costs` | No recurring line for continuous monitoring, annual assessment or federal hosting delta. | Add each missing recurring line with an anchor or an owned assumption. An ROI without them overstates the return. |
| `no_soc2_iso_netting` | No assumption is tagged "soc2_iso_netting", so existing evidence is not netted against the control gap. | Add an owned assumption stating how much of the control gap existing evidence covers (0 if none) and tag it. |
| `contingency_below_class` | Contingency is 29.0% of base cost; estimate class 5 runs at least 30% above the point estimate. | Raise contingency to at least 30% of base cost, or move the estimate to a tighter class with the evidence that class needs. |
| `timeline_not_checkable` | The model lacks as_of or authorization_month, so its timeline cannot be compared with published deadlines. No statement is made here that no deadline is crossed. | Set as_of and authorization_month on the cost model. |
| `price_basis_unstated` | The price basis is not stated: price_year and rate_basis are missing, so it is not known what year's dollars the amounts are in or whether discount rate 0.1 (assumption B-DR) is real or nominal. | State price_year (the year whose dollars the amounts are in) and rate_basis (real or nominal) on the cost model, from the owner of the discount-rate assumption. The GAO Cost Estimating Guide and OMB Circular A-94 require the price year, and a real rate for constant dollars or a nominal rate for inflated dollars. Do not pick one to clear this flag. |

### Rate checks

| Line | Anchor | Owner's rate (likely) | Fetched figure | Result |
|---|---|---|---|---|
| L01 | `gsa-calc` | 200 USD per contractor hour | none | rate not re-checked today |

As for model A: the line names no labor category, so no figure was fetched and no fetch failed.

### Assumption register

| Id | Text | Owner | Basis | Range | Who can confirm |
|---|---|---|---|---|---|
| B-DR | EXAMPLE: company hurdle rate used as the discount rate (value 0.10) | EXAMPLE CFO | EXAMPLE: finance policy | 0.08 to 0.12 | EXAMPLE CFO |
| B-OPP | EXAMPLE: roadmap work displaced | EXAMPLE Owner | EXAMPLE: engineering weeks diverted | 0 to 40,000 | EXAMPLE product lead |
| B-CONT | EXAMPLE: contingency reserve | EXAMPLE Owner | EXAMPLE: sized to estimate class 5 | 20,000 to 40,000 | EXAMPLE CFO |

### Track record

Track record: no actual outcomes are recorded yet, so forecast accuracy is unmeasured. Record actuals in reports/<decision_id>/outcomes.yaml.

### Managed vs self-owned

Not applicable, for the same reason as model A.
