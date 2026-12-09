# Missing inputs

```
Inputs are missing in examples/fernhill/decision.yaml, so no cost, NPV or expected value was computed. Nothing was filled in. 22 cost line(s) Unanchored; Missing: 3 probability(ies), 6 assumption(s), 15 other input(s); 3 file problem(s). 6 item(s) need someone named who can confirm them.

Unanchored cost lines, option A (costs/A_whole_product.yaml):
  - line 1 [readiness] Boundary drawing and gap assessment for the whole product: null: low, likely, high; anchor gsa-calc is named; no amount has been taken from it
  - line 2 [engineering] Federal environment build (storage, logging, key management, text-extraction and e-signature connections): null: low, likely, high; anchor bls-oews is named; no amount has been taken from it
  - line 3 [hosting_delta] Separate federal environment: null: low, likely, high; no published anchor and no owned assumption
  - line 4 [tooling] Vulnerability scanning and log monitoring for the federal environment: null: low, likely, high; no published anchor and no owned assumption
  - line 5 [assessment] Independent assessment (initial): null: low, likely, high; no published anchor and no owned assumption
  - line 6 [assessment] Yearly assessment: null: low, likely, high; no published anchor and no owned assumption
  - line 7 [staff] Security operations and compliance staff: null: low, likely, high; anchor bls-oews is named; no amount has been taken from it
  - line 8 [conmon] Monthly vulnerability and change reporting: null: low, likely, high; no published anchor and no owned assumption
  - line 9 [gtm] Federal sales and proposal effort: null: low, likely, high; no published anchor and no owned assumption
  - line 10 [contingency] Reserve sized to estimate class 5: null: low, likely, high; no published anchor and no owned assumption

Unanchored cost lines, option B (costs/B_federal_edition.yaml):
  - line 1 [readiness] Boundary drawing and gap assessment for the federal edition: null: low, likely, high; anchor gsa-calc is named; no amount has been taken from it
  - line 2 [engineering] Split the federal edition from the main product: null: low, likely, high; assumption A5 is named; it gives no amount yet
  - line 3 [engineering] Federal environment build (storage, logging, key management): null: low, likely, high; anchor bls-oews is named; no amount has been taken from it
  - line 4 [hosting_delta] Separate federal environment: null: low, likely, high; no published anchor and no owned assumption
  - line 5 [tooling] Vulnerability scanning and log monitoring for the federal environment: null: low, likely, high; no published anchor and no owned assumption
  - line 6 [assessment] Independent assessment (initial): null: low, likely, high; no published anchor and no owned assumption
  - line 7 [assessment] Yearly assessment: null: low, likely, high; no published anchor and no owned assumption
  - line 8 [staff] Security operations and compliance staff: null: low, likely, high; anchor bls-oews is named; no amount has been taken from it
  - line 9 [staff] Engineers who keep the two editions in step: null: low, likely, high; anchor bls-oews is named; no amount has been taken from it
  - line 10 [conmon] Monthly vulnerability and change reporting: null: low, likely, high; no published anchor and no owned assumption
  - line 11 [gtm] Federal sales and proposal effort: null: low, likely, high; no published anchor and no owned assumption
  - line 12 [contingency] Reserve sized to estimate class 5: null: low, likely, high; no published anchor and no owned assumption

Missing probabilities:
  - decision.yaml, uncertainty U1: p (probability of: The first agency accepts the federal edition without text extraction); owner VP Sales; who can confirm: Records officer at the prospect agency
  - decision.yaml, uncertainty U2: p (probability of: A federal edition can be certified as its own offering, apart from the commercial product); owner Head of Security; who can confirm: FedRAMP Consolidated Rules (pinned release)
  - decision.yaml, uncertainty U3: p (probability of: An agency order is signed within 12 months of certification); owner VP Sales; who can confirm: Contracting officer at the prospect agency

Missing assumption values (the owner supplies them):
  - decision.yaml, assumption A1: basis, range (Yearly subscription price for one agency); owner VP Sales
  - decision.yaml, assumption A2: basis, range (Agencies signed per year after certification); owner VP Sales
  - decision.yaml, assumption A3: basis, range (Share of agency buyers who need text extraction at launch); owner VP Sales
  - decision.yaml, assumption A4: basis, range (Discount rate (company hurdle rate)); owner CFO
  - decision.yaml, assumption A5: basis, range (Engineering months to split the federal edition from the main product); owner VP Engineering
  - decision.yaml, assumption A6: range (for a yes/no statement, give the two alternatives) (The federal edition can add text extraction later without a new certification); owner Head of Security

Who can confirm, not yet named (ask the user for each, for this scenario):
  - decision.yaml, assumption A1: who_can_confirm (Yearly subscription price for one agency); owner VP Sales
  - decision.yaml, assumption A2: who_can_confirm (Agencies signed per year after certification); owner VP Sales
  - decision.yaml, assumption A3: who_can_confirm (Share of agency buyers who need text extraction at launch); owner VP Sales
  - decision.yaml, assumption A4: who_can_confirm (Discount rate (company hurdle rate)); owner CFO
  - decision.yaml, assumption A5: who_can_confirm (Engineering months to split the federal edition from the main product); owner VP Engineering
  - decision.yaml, assumption A6: who_can_confirm (The federal edition can add text extraction later without a new certification); owner Head of Security

Missing, other inputs:
  - costs/A_whole_product.yaml, line 7: ramp (months to reach full staffing, or remove the key if there is no ramp)
  - costs/A_whole_product.yaml, model: discount_rate (assumption A4 has no `value`: the discount rate is an owned assumption and the run stops without it)
  - costs/A_whole_product.yaml, revenue federal: acv (refers to assumption A1, which has no `value`)
  - costs/A_whole_product.yaml, revenue federal: p_stage (refers to uncertainty U3, whose p is null)
  - costs/A_whole_product.yaml, revenue federal: ramp (refers to assumption A2, which has no `value`)
  - costs/A_whole_product.yaml, revenue federal: earliest_month (the first month revenue can start)
  - costs/A_whole_product.yaml, model: authorization_month (revenue depends on authorization, so the model needs the month authorization is expected, with the owned assumption behind it (`authorization_assumption`))
  - costs/B_federal_edition.yaml, line 8: ramp (months to reach full staffing, or remove the key if there is no ramp)
  - costs/B_federal_edition.yaml, line 9: ramp (months to reach full staffing, or remove the key if there is no ramp)
  - costs/B_federal_edition.yaml, model: discount_rate (assumption A4 has no `value`: the discount rate is an owned assumption and the run stops without it)
  - costs/B_federal_edition.yaml, revenue federal: acv (refers to assumption A1, which has no `value`)
  - costs/B_federal_edition.yaml, revenue federal: p_stage (refers to uncertainty U3, whose p is null)
  - costs/B_federal_edition.yaml, revenue federal: ramp (refers to assumption A2, which has no `value`)
  - costs/B_federal_edition.yaml, revenue federal: earliest_month (the first month revenue can start)
  - costs/B_federal_edition.yaml, model: authorization_month (revenue depends on authorization, so the model needs the month authorization is expected, with the owned assumption behind it (`authorization_assumption`))

File problems (the file reads differently from what was written):
  - decision.yaml, leveraged service 6 (PostgreSQL (self-hosted)): `role` was cut at 1 unquoted comma(s): YAML read "inside the boundary" as separate key(s) with no value. Put the whole value in quotes. As written it reads: "workflow database, inside the boundary"
  - costs/A_whole_product.yaml, line 2: `item` was cut at 3 unquoted comma(s): YAML read "logging", "key management", "text-extraction and e-signature connections)" as separate key(s) with no value. Put the whole value in quotes. As written it reads: "Federal environment build (storage, logging, key management, text-extraction and e-signature connections)"
  - costs/B_federal_edition.yaml, line 3: `item` was cut at 2 unquoted comma(s): YAML read "logging", "key management)" as separate key(s) with no value. Put the whole value in quotes. As written it reads: "Federal environment build (storage, logging, key management)"

Also needed once the nulls are filled:
  - costs/A_whole_product.yaml: 10 cost line(s) give no `unit`. State what each amount is per (USD per month, USD per year, USD per assessment): a recurring amount is charged every month unless `period_months` says otherwise.
  - costs/A_whole_product.yaml: Cost lines carry no `id`; reports refer to them by position (line 1, line 2, ...). Add ids to name them.
  - costs/A_whole_product.yaml: The decision tree points at scenario(s) npv_if_U3, npv_if_not_U3, which this model does not define under `scenarios`.
  - costs/B_federal_edition.yaml: 12 cost line(s) give no `unit`. State what each amount is per (USD per month, USD per year, USD per assessment): a recurring amount is charged every month unless `period_months` says otherwise.
  - costs/B_federal_edition.yaml: Cost lines carry no `id`; reports refer to them by position (line 1, line 2, ...). Add ids to name them.
  - costs/B_federal_edition.yaml: The decision tree points at scenario(s) npv_if_U3, npv_if_not_U3, which this model does not define under `scenarios`.

Left open (stops nothing):
  - decision.yaml, leveraged service 1 (Amazon S3): region unspecified; cannot confirm scope
  - decision.yaml, leveraged service 2 (Amazon Textract): region unspecified; cannot confirm scope
  - decision.yaml, leveraged service 3 (Adobe Acrobat Sign): region unspecified; cannot confirm scope
  - decision.yaml, leveraged service 4 (Okta Workforce Identity): region unspecified; cannot confirm scope
  - decision.yaml, leveraged service 5 (Twilio SendGrid): region unspecified; cannot confirm scope
  - decision.yaml, leveraged service 6 (PostgreSQL (self-hosted)): region unspecified; cannot confirm scope
  - decision.yaml, qualitative_criteria: not scored yet, so the matrix shows them empty and no Tension note can be drawn: Fit with what the first agency asked for (A, B); Number of outside services inside the boundary (A, B); Effort to keep two editions in step (A, B); Speed of shipping new features to commercial customers (A, B)
  - costs/A_whole_product.yaml, line 10: contingency will be checked against the Class 5 range once there is a cost basis. No reserve has been filled in, and none has been validated.
  - costs/B_federal_edition.yaml, line 12: contingency will be checked against the Class 5 range once there is a cost basis. No reserve has been filled in, and none has been validated.
```
