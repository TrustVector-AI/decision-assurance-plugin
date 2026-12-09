# Walkthrough: a decision with its inputs left blank

> **Fictional example.** Fernhill Docs and its plans are invented
> ([PERSONAS.md](../../PERSONAS.md)). Cloud-service names are real public names, used to
> show the FedRAMP Marketplace check. Sources are quoted as they read on 2026-12-09
> (UTC), the date the reports carry.

**Shows:** what the plugin does when it does not have the numbers yet, FedRAMP rule
claims checked against the rules' JSON records, a term that sounds like FedRAMP's but
is not, and the leveraged-service check.

## The situation

Fernhill Docs is weighing two ways to offer its product to federal agencies: put the
whole product through FedRAMP 20x, or certify a smaller federal edition that leaves
out text extraction and e-signature. The Head of Security has written the record,
[`examples/fernhill/decision.yaml`](../../examples/fernhill/decision.yaml), with:

- two options, each with a cost model (10 lines for the whole product, 12 for the
  federal edition);
- three uncertainties and six assumptions;
- five claims, including "The Consolidated Rules let a provider list a reduced product
  as a Limited Scope Offering";
- six cloud services the product is built on (`leveraged_services`);
- qualitative criteria and a gate.

Every cost, probability and assumption value is `null`: nobody has supplied them yet.

## 1. Run it

```text
/decision-assurance:assure /full/path/to/examples/fernhill/decision.yaml
```

## 2. The run stops before any math

Validation exits 3 (inputs left blank). The plugin computes no cost, NPV or expected
value, and writes no brief. It does not fill anything in. Instead,
[`missing-inputs.md`](../../examples/fernhill/sample-output/missing-inputs.md) lists:

- all 22 cost lines, with no low, likely or high value (**Unanchored**);
- U1, U2 and U3 with no probability, and A1 to A6 with no value (**Missing**);
- who can confirm each assumption, left open because the sample run was unattended
  and could not ask;
- 15 other inputs the cost models need, such as the authorization month;
- 3 values that YAML cut short at an unquoted comma, so the file reads differently
  from what was written. One is a service's role: YAML read "workflow database" and
  took "inside the boundary" for a separate key. The plugin reports the cut and checks
  the value as it was written.

[`stopped.md`](../../examples/fernhill/sample-output/stopped.md) records which steps
ran and which did not, for someone who opens the folder later.

## 3. The fact check still runs

The claims need no numbers, so they are checked. From
[`factcheck.md`](../../examples/fernhill/sample-output/factcheck.md):

| | Verdict | Why, in short |
| --- | --- | --- |
| C1 | Supported | The Getting Started page says FedRAMP itself can be the sponsor for 20x |
| C2 | Partially supported | Notice before the change is required only for transformative changes; for adaptive changes the notice comes after |
| C3 | Partially supported | The scope rule has two tests; "no federal customer data passes through it" meets only the first |
| C4 | Partially supported | "Limited Scope Offering" is neither defined nor used in the rules; they say only that the provider identifies the resources that make up the offering |
| C5 | Partially supported | An independent assessment is required for Classes B, C and D, not for Class A |
| U2 | Unverifiable | The record gives no probability and no rule identifier to check |

Things to notice:

- **Rule claims rest on rule records.** C2 to C5 were judged against each rule's
  record in the Consolidated Rules, downloaded in the run, and cited by release, rule
  identifier and JSON path. The defined terms each rule uses are shown under the
  verdict, because FedRAMP's definitions decide what the rule means.
- **A process claim may rest on a page.** C1 is about how to apply, so it rests on a
  fedramp.gov page, and it is the one verdict the run counts as machine-checked.
- **No release is pinned, so the rule verdicts wait on you.** The run read the release
  fedramp.gov served that day (CR26.v33) and says it is a preview, not an approved
  baseline. Pinning a release is your decision
  ([Regulatory Watch](regulatory-watch.md)).
- **The term check.** For C4 the plugin searched the release for "Limited Scope
  Offering", found it neither defined nor used, and did not supply a meaning for it.
- **The re-check is read.** C2 was sent to the independent verifier. Its reply is
  saved in [`recheck/C2.json`](../../examples/fernhill/sample-output/recheck/C2.json),
  and the self-check compares that reply with the verdict.

## 4. Leveraged services

The six services are checked one by one as `LS1` to `LS6`. None has a confirmed
authorization scope, for two reasons the summary states: the FedRAMP Marketplace
returned no listing data in the run, and every region in the record is `TBD`. A
provider's own page is not accepted in place of the Marketplace. The next step is a
person reading the listings and giving a region for each service.

## 5. What to do next

1. Quote the three values that hold commas.
2. Fill in the cost lines, each with an anchor or an owned assumption.
3. Give each uncertainty a probability and each assumption a value, owner and
   who-can-confirm.
4. Reword the claims the fact check narrowed, and run `/assure` again. The math then
   runs.

## Files

[`examples/fernhill/sample-output/`](../../examples/fernhill/sample-output/):
`summary.md`, `missing-inputs.md`, `stopped.md`, `factcheck.md`, `factcheck.json`,
`recheck/C2.json`.
