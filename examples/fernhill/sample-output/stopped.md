Run stopped on 2026-12-09.

The decision record `decision.yaml` (fernhill-federal-edition) is well formed, but inputs were left null, so the validator stopped the run before any math (`schemas.validate` exit 3). In the validator's words:

> Inputs are missing in decision.yaml, so no cost, NPV or expected value was computed. Nothing was filled in. 22 cost line(s) Unanchored; Missing: 3 probability(ies), 6 assumption(s), 15 other input(s); 3 file problem(s). 6 item(s) need someone named who can confirm them.

Problems, as the validator listed them:

- Unanchored cost lines: all 10 lines of `costs/A_whole_product.yaml` (option A) and all 12 lines of `costs/B_federal_edition.yaml` (option B) have null low, likely and high amounts.
- Missing probabilities: U1 (owner VP Sales), U2 (owner Head of Security), U3 (owner VP Sales).
- Missing assumption values: A1, A2, A3 (owner VP Sales), A4 (owner CFO), A5 (owner VP Engineering): basis and range; A6 (owner Head of Security): the two alternatives.
- Who can confirm, not yet named: A1, A2, A3, A4, A5, A6. This was an unattended run, so nobody could be asked; nothing was written into the record and all six stay open. They wait for the user.
- Missing, other inputs, in each cost model: staffing ramp, discount_rate (assumption A4 has no value), revenue acv (A1), p_stage (U3), ramp (A2), earliest_month, and authorization_month.
- File problems (values cut at an unquoted comma): `decision.yaml` leveraged service 6 `role`; `costs/A_whole_product.yaml` line 2 `item`; `costs/B_federal_edition.yaml` line 3 `item`. Put each whole value in quotes.
- Also needed once the nulls are filled: a `unit` and an `id` on every cost line, and the scenarios `npv_if_U3` and `npv_if_not_U3` that the decision tree points at, which neither cost model defines.

The full listing is in `missing-inputs.md`.

Steps run: record validation; the fact check (`factcheck.md`, `factcheck.json`), including the Marketplace check of every leveraged service.

Steps not run: cost and ROI verification (no `cost-roi.md`), the decision-tree engine (no `decision.md`, no `decision.json`), the finished decision report and its self-check, and the CFO brief (no `brief.md`). No figure was computed and none is given here. No option is recommended.
