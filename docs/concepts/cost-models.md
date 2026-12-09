# Cost models

Each option that costs money points at a cost model: a YAML file of cost lines,
revenue, risks and scenarios. The cost engine turns it into NPV, payback, break-even
and staffing, at P50 and P80.

## Every number needs a source

Each cost line carries exactly one of:

- an **anchor**: a registry source that publishes the rate (BLS wage data, GSA CALC+
  labor rates); or
- an **assumption**: the id of an owned assumption, with its basis, range and who can
  confirm it. A vendor's price is always this kind: an owned assumption that rests on
  a written quote you hold.

A line with neither, or with a blank value, is **Unanchored**. The verifier lists every
one; it never fills one in. A vendor price without a written quote is Unanchored too.
There is no official cost benchmark for FedRAMP, and the cost report says so with
its two sources; a GAO report can show that, but it does not anchor a cost line.

## The cost elements

Lines are grouped into ten elements (`wbs`): `readiness`, `engineering`,
`hosting_delta`, `tooling`, `assessment`, `staff`, `conmon`, `gtm`,
`opportunity_cost` and `contingency`. Two optional ones describe a managed boundary:
`managed_boundary_fee` (fixed fee, revenue share and minimum) and `exit_cost` (the
cost to leave, paid only in a stress case).
[wbs.md](../../skills/cost-roi-verify/references/wbs.md) says what each includes and
which anchor it needs.

## What the engine works out

| Output | Meaning |
| --- | --- |
| P50 and P80 cost | Each line's low, likely and high values combined into a distribution |
| NPV, payback, break-even | From the revenue lines, the discount rate (an owned assumption; there is no default) and the authorization month |
| Staffing | Peak and steady-state FTE, and FTE-months by element |
| Cost of delay | What one month of slip costs, and 3, 6 and 12 months |
| Build versus buy | Each `choice_group` compared on money, people, months and risk |
| Monte Carlo | Optional simulation of the whole model (`--monte-carlo`). It runs only when you ask for it, and never in a `--fast` run |

## Red flags

The verifier also looks for known overspend patterns: contingency below what the
estimate class needs, an authorization month after a published FedRAMP deadline, a
staff line with no FTE, a value outside the range of the assumption it cites, and
others. Each red flag names the line and the reason. A managed-boundary fee counts
as cost in these checks: it is in the base the contingency share is measured against,
in the total of a scenario that stops at a gate, and among the vendor lines that need
a written quote.

## Estimate classes

`estimate_class` (1 to 5) names one of the estimate classes of AACE Recommended
Practice 18R-97 (registry entry `aace-18r97`). Each class has a range around the
point estimate, widest for class 5; the ranges the engine uses are in
[wbs.md](../../skills/cost-roi-verify/references/wbs.md). The engine reports cost and
NPV at both edges of the range, and the verifier checks the contingency against the
class. 18R-97 was written for the process industries, so using it for a compliance
program is your method choice, and the report says so.

## Spreadsheet export

```bash
uv run python -m scripts.xlsx_export examples/quickstart/costs/A.yaml /full/path/to/out.xlsx
```

Run from the plugin folder, it writes the model as a workbook with live formulas,
for a finance team to inspect.

Every field is described in the
[full reference](../reference.md#cost-model-schemascost_modelpy).
