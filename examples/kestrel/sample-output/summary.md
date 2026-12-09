# Decision assurance summary: EXAMPLE: Should we stand up an authorized federal environment on customer intent alone, and if so how?

Sources checked on 2026-12-09. Decision `example-build-vs-buy`, as of 2026-12-05, owner EXAMPLE Owner.

## Recommendation

**D: EXAMPLE: do not pursue now; revisit at the next gate.** Expected value 0 at P50 cost, 0 at P80 cost.
Best option that spends (B): cost 9,296,883 (P50) to 9,506,916 (P80), peak 8.7 FTE, authorization in month 16. Downside: 65% chance of NPV -2,544,752.
Other options (EV at P50 / P80): A -914,004 / -1,032,201; B -833,607 / -952,360; C -885,942 / -1,037,396.
Changes to C if U1 reaches p = 0.51 (assumed now: 0.35). That is at P50 cost; at P80 cost the switch is at p = 0.54.
**Best on the numbers, not yet safe to act on:** 0 failed claims, 2 unverifiable claims, 0 claims not checked, 0 unanchored cost lines, 6 red flags.

## Ask first

1. **U1** EXAMPLE: a federal sponsor confirms in writing (today there is intent…: worth up to 952,666 at P50 cost (859,123 at P80 cost). Ask EXAMPLE agency contracting officer; evidence: EXAMPLE signed sponsorship letter or funded requirement.

## Claims that failed

- None Contradicted, Outdated or Disputed.
- Unverifiable: C1, C2.

## Unanchored cost lines

- None. Every line has a registry anchor or an owned assumption.

## Red flags

- `program` **revenue_before_authorization**: [images=inhouse, platform=selfhost; images=vendor, platform=selfhost] Authorization is modelled for month 16, but R1 starts month 10, R2 starts month 10. Counted from month 16, not earlier: R1, R2 (depends on authorizat…
- `program` **contingency_charged_in_full_at_stop_gate**: [scenario self_inhouse_no_sponsor] A stopped scenario is charged the whole reserve: stops after month 6 of 60 but is charged one-time contingency line CONT-S in full: 1,700,000 at the PERT mean, 66.7% of this scenario's…
- `program` **contingency_charged_in_full_at_stop_gate**: [scenario self_vendor_no_sponsor] A stopped scenario is charged the whole reserve: stops after month 6 of 60 but is charged one-time contingency line CONT-S in full: 1,700,000 at the PERT mean, 68.2% of this scenario's…
- `program` **contingency_charged_in_full_at_stop_gate**: [scenario platform_vendor_no_sponsor] A stopped scenario is charged the whole reserve: stops after month 6 of 60 but is charged one-time contingency line CONT-M in full: 2,000,000 at the PERT mean, 69.7% of this scenari…
- `program` **deadline_cleared_by_assumption**: [images=inhouse, platform=selfhost; images=vendor, platform=selfhost] Modelled authorization (2028-04-05, month 16) falls after 7 published deadline(s): 2027-01-01: All new applications for FedRAMP Rev5 Certification mu…
- `program` **deadline_cleared_by_assumption**: [images=vendor, platform=managed] Modelled authorization (2027-10-05, month 10) falls after 6 published deadline(s): 2027-01-01: All new applications for FedRAMP Rev5 Certification must follow the Consolidated Rules for…

## Verification log

- machine-checked: 0
- needs user confirmation: 2 (C1, C2)
- assumption: 2 (A1, U1)

Detail: `factcheck.md`, `cost-roi.md`, `decision.md` in this folder.
