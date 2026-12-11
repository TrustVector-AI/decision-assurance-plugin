# Cost model reference

Read this before scoring a cost model. It defines the ten cost elements, the anchor
each one needs, the estimate classes, the ROI method and how build-versus-buy choices
are written.

## Work breakdown structure

Every cost line carries one `wbs` value. A model that leaves an element out is not
comprehensive; an element that is truly zero is entered as a zero line with an owned
assumption that says why.

| # | `wbs` | Includes | Main driver | Anchor or required evidence | Timing |
| --- | --- | --- | --- | --- | --- |
| 1 | `readiness` | Security categorization (FIPS 199), boundary definition, gap assessment, advisory | Components in the boundary | Contractor rates: `gsa-calc` | One-time |
| 2 | `engineering` | Boundary build, FIPS 140-validated crypto, phishing-resistant MFA, logging, scanning, validation automation, image pipeline, platform integration | Size of the control gap against existing SOC 2 or ISO evidence | Internal loaded labor: `bls-oews` plus the user's burden assumption | One-time |
| 3 | `hosting_delta` | Separate environment or region, duplicate services, egress; or a third-party platform's fee where it includes hosting | Infrastructure footprint | Cloud provider public price list (government against commercial region); a written quote for a platform | Recurring |
| 4 | `tooling` | SIEM, scanners, CSPM, GRC platform, machine-readable package tooling, hardened image subscription | Assets and seats | Written quotes | Recurring |
| 5 | `assessment` | Initial assessment, annual assessment, penetration test | Boundary size, impact level | No official price data: two or more written quotes | One-time and annual |
| 6 | `staff` | GRC, security engineering, SRE, support coverage, image maintenance, vendor management | FTEs × ramp × loaded rate | `bls-oews` plus the user's burden assumption | Recurring |
| 7 | `conmon` | Monthly scanning, POA&M, significant-change reviews, reporting | Change rate | Derived from rows 4–6 | Recurring |
| 8 | `gtm` | Capture, contract vehicle or reseller, proposal effort | Number of pursuits | Internal, owned assumption | Recurring |
| 9 | `opportunity_cost` | Roadmap work displaced | Engineering weeks diverted | Internal; must be stated even if 0 | One-time |
| 10 | `contingency` | Reserve sized to the estimate class and the risk register | Estimate class | Estimate-class range | One-time |

Each line has exactly one of:

- `anchor: <registry-id>`: a published rate source in `references/source-registry.yaml`.
- `assumption: <id>`: an owned assumption (owner, basis, range, who can confirm).

A T5 source is never an anchor. There is no official FedRAMP cost benchmark (registry:
`gao-fedramp`, `fedramp-notices`), so assessment, tooling and platform costs come from
written quotes.

## Line fields that shape the result

| Field | Meaning |
| --- | --- |
| `low`, `likely`, `high` | Three-point estimate per unit, per period |
| `quantity` | Units per period (hours, FTEs, seats) |
| `timing` | `one_time` or `recurring` |
| `start_month`, `end_month`, `period_months` | When a line is charged; `period_months: 12` is annual |
| `duration_months` | One-time lines only: spread the cost evenly over this many months |
| `ramp_months` | Recurring lines: months to reach full rate (hiring lag) |
| `after_authorization` | `start_month` counts from the authorization month, so the line moves with it; `end_month` stays a calendar month. The integrity checks flag a line that has both (`after_authorization_end_month`) and give the number of months it is charged. |
| `fte` | People the line represents at full ramp; feeds the staffing profile, does not change cost |
| `vendor`, `quotes` | Vendor whose price this is, and the number of written quotes held |
| `when` | Count the line only when a build-versus-buy choice is made |
| `escalation_rate` | Annual escalation as a fraction (0.03 is 3% a year; -0.2 to 0.5; default 0). The amount in model year k (k = 0 for months 1-12) is multiplied by (1 + rate)^k. Use it with a `nominal` `rate_basis`; leave it at 0 for constant dollars unless the price rises faster than inflation |

The model itself states `price_year` (the year whose dollars the amounts are in) and
`rate_basis` (`real` or `nominal`). Left out, the integrity checks report
`price_basis_unstated`; a nominal rate over more than a year with no escalated line
is reported as `nominal_rate_constant_dollars`.

A key may appear only once in a mapping: a repeated key is an error, because the
second would replace the first without a word. `.inf` and `.nan` are rejected.
Inputs the engine cannot use as written are reported by the integrity checks, not
repaired: a line that is never charged inside the horizon, a line that starts with
authorization but ends in a fixed calendar month, a staff line with no `fte`, an
authorization month below 1 or beyond the horizon, revenue that starts beyond the
horizon, and a value outside the range of the assumption it cites.

## Build versus buy

A choice group is one need that can be met more than one way. Each option is `build`
(in-house) or `buy` (a vendor). Lines and risks carry `when` to say which option they
belong to, and every scenario picks one option per group.

```yaml
choice_groups:
  - id: images
    name: Hardened container images
    options:
      - {id: vendor, name: "Buy hardened images", kind: buy}
      - {id: inhouse, name: "Build and maintain in-house", kind: build}
  - id: platform
    name: Authorized environment
    options:
      - {id: selfhost, name: "Build and self-host", kind: build}
      - id: managed
        name: "Third-party authorization platform"
        kind: buy
        authorization_delta_months: -6     # owned assumption required
        assumption: A-PLATFORM-TIME

scenarios:
  - {id: self_inhouse, choices: {images: inhouse, platform: selfhost}}
  - {id: platform_vendor, choices: {images: vendor, platform: managed}}
```

What a complete option contains:

| Option kind | Must have | Why |
| --- | --- | --- |
| `build` | A one-time engineering line and a recurring line with `fte` | Building is followed by patching, rebuilding and evidence, every month |
| `buy` | A line with `vendor` and `quotes`, and a line with `fte` | The fee is only part of it: integration, vendor management and the customer's share of controls stay in-house |

An option that changes time to authorization sets `authorization_delta_months` and
names the owned assumption behind it. Revenue that depends on authorization and lines
marked `after_authorization` then move with it, which is how "faster to market" shows
up in NPV instead of in prose.

`uv run python -m scripts.cost_engine <cost.yaml> --compare` prints one row per
scenario: authorization month, cost at P50 and P80, vendor spend, labor, peak and
steady-state FTE, NPV, payback, expected risk cost and the cost of one month of slip.

The tool never supplies a vendor's price, a team size or a schedule. Those are the user's
inputs, backed by quotes and owned assumptions.

## Risk register

```yaml
risks:
  - id: RK1
    text: Boundary build overruns
    p: 0.4
    impact_low: 100000
    impact_likely: 250000
    impact_high: 500000
    delay_months: 3
    owner: Engineering lead
    assumption: A-RISK
    when: {platform: selfhost}
```

Expected cost is `p × PERT mean of the impact`, summed over the risks that apply to a
scenario. It is reported next to contingency and is not subtracted from NPV, because
contingency is already a cost line. Contingency below expected risk cost is a red flag.

## Estimate classes

Ranges are from AACE Recommended Practice 18R-97 (registry: `aace-18r97`), read from
AACE's public sample; the engine's copy is `scripts/estimate_classes.yaml`. 18R-97 is
written for the process industries, so applying it to a compliance program is the user's
method choice, stated in the report.

| Class | Typical stage here | Low range | High range |
| --- | --- | --- | --- |
| 5 | Concept, no boundary defined | −20% to −50% | +30% to +100% |
| 4 | Boundary drafted, gap list rough | −15% to −30% | +20% to +50% |
| 3 | Gap assessment done, quotes in hand | −10% to −20% | +10% to +30% |
| 2 | Detailed plan, staffing named | −5% to −15% | +5% to +20% |
| 1 | Contracted, in execution | −3% to −10% | +3% to +15% |

Report cost and NPV at both edges of the class range, not only the point value.
Contingency should be at least the narrow high edge of the class.

## ROI method

- **Three-point estimates.** PERT mean = (low + 4 × likely + high) / 6; standard
  deviation = (high − low) / 6.
- **P50 and P80.** P50 is the sum of PERT means. P80 = P50 + 0.8416 × σ, where σ
  combines the lines as independent. Lines that move together make the true P80
  higher. The engine lists lines that share an anchor or an assumption
  (`method.shared_basis_groups`) and gives a what-if P80 with each group moving
  together (`what_if_shared_basis_moves_together`). It is a what-if for the reader,
  never the reported P80.
- **Contingency.** A one-time contingency line is charged in full in its start
  month, including in a scenario that stops before the horizon. A stopped scenario
  therefore carries the whole reserve unless the reserve starts after the gate or is
  spread with `duration_months`. The integrity checks flag it and give its share of
  the stopped scenario's cost.
- **Net present value.** Monthly cash flows discounted at the annual rate:
  factor = (1 + r)^(−month / 12). The rate is the company hurdle rate, an assumption
  owned by the CFO. OMB Circular A-94 (registry: `omb-a-94`) is a public-sector
  cross-check only.
- **Risk-adjusted revenue.** Annual contract value × stage probability × ramp.
  Revenue that depends on authorization never starts before the authorization month.
- **Payback.** The month after the last month in which cumulative undiscounted net
  cash flow is negative, so the program stays at or above zero from then to the
  horizon. `payback_note` says which case applies: "pays back and stays positive",
  "does not pay back within the horizon" or "never cash-negative". The last two have
  no payback month.
- **Break-even customers.** Discounted cost divided by the average discounted revenue
  of one won customer, rounded up.
- **Cost of delay.** NPV recomputed with authorization slipped by 3, 6 and 12 months;
  the loss divided by the months of slip.
- **Stage-gate option value.** "Fund to the next gate, then decide" compared with
  "commit the full program now": the value of waiting for a confirmed sponsor.
- **Sensitivity.** A tornado of cost lines by NPV swing, and beside it the swing
  from each owned assumption across its range: authorization month, discount rate
  and stage probabilities. Monte Carlo (triangular, 10,000 runs, fixed seed) is
  optional and off by default; it samples a different distribution, so its P50 and
  P80 are not comparable with the analytic ones.

## GAO four characteristics

From the GAO Cost Estimating and Assessment Guide, GAO-20-195G (registry:
`gao-cost-guide`).

| Characteristic | Met when |
| --- | --- |
| Comprehensive | All ten elements present; recurring costs included; nothing double-counted or left out; each option carries all of its costs |
| Well-documented | Every line traces to an anchor or a complete owned assumption; quotes on file; the method is stated |
| Accurate | Rates match the fetched anchors within 20%; the arithmetic reproduces; no embedded regulatory claim is Contradicted or Outdated |
| Credible | Ranges on the main drivers; sensitivity shown; P50 and P80 given; contingency matches the class and the risk register; largest lines cross-checked |
