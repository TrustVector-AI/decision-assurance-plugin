# Decision records

A decision record is one YAML file that says what is being decided and on what basis.
Every skill reads it. Start from an example:

- [`examples/quickstart/decision.yaml`](../../examples/quickstart/decision.yaml): two
  options, the smallest complete record.
- [`examples/kestrel/decision.yaml`](../../examples/kestrel/decision.yaml): four
  options with build-versus-buy choices.
- [`examples/fernhill/decision.yaml`](../../examples/fernhill/decision.yaml): values
  left blank, leveraged cloud services, qualitative criteria and gates.
- [`examples/quarry/decision.yaml`](../../examples/quarry/decision.yaml): claims only,
  for a fact check on its own.

Check a record at any time, from the plugin folder, with the full path of the record:

```bash
uv run python -m schemas.validate decision /full/path/to/decision.yaml
```

Exit 0 means valid. Exit 1 means invalid or unreadable (each problem is listed). Exit
3 means values were left blank: each is listed, and the listing ends by saying
whether the rest of the record is well formed or naming the schema problems besides
the blanks.

## The parts

| Part | What goes in it |
| --- | --- |
| `decision_id`, `as_of`, `question`, `owner` | Which decision, and the date claims are judged against |
| `options` | The choices, each with an optional `cost_ref` pointing at its cost model |
| `claims` | Statements of fact the decision relies on. Each has a `type`: `regulatory`, `process`, `numeric`, `methodology` or `leveraged_service` |
| `uncertainties` | Events whose outcome changes the answer, each with a probability `p`, a `basis` (`assumption`, or `source:<registry-id>` when a source states it), an owner and who can confirm it |
| `tree` | How options and uncertainties combine: one decision node, chance nodes, and terminal nodes that take their payoff from a cost model scenario |
| `assumptions` | Judgments, each with an owner, a basis, a range and who can confirm it |
| `gates` | What must be true to proceed, and what triggers a pause. Each criterion should name a number, a date or a document |
| `leveraged_services` | Cloud services the offering is built on. Each is checked against the FedRAMP Marketplace for the region and role you give |
| `qualitative_criteria` | Things that matter but are not money, scored 1 to 5 per option with one line of evidence. Shown beside expected value, never added to it |
| `asks`, `evidence` | What buyers asked for, kept apart by how firm it is (heard, asked, written request, draft term, committed), and what was observed |

Every field is described in the [full reference](../reference.md#writing-a-decision-record).

One rule of the tree is easy to miss. A cost model can write a revenue line's
probability as an uncertainty (`p_stage: U1`). A terminal that sits under a chance node
on that uncertainty must take its payoff from a scenario in which the uncertainty is
already settled for that branch: `npv_if_U1` under the first child (the outcome that
has the uncertainty's `p`), `npv_if_not_U1` under the others, or a scenario with
`given`. A terminal that is not under that chance node must not use a scenario whose
revenue is still multiplied by the uncertainty's probability. Otherwise the probability
is applied twice, once by the scenario and once by the tree, and the expected value is
wrong. The engine stops and names the terminal when the two disagree.

## Claims versus assumptions

A **claim** can be checked against a source: "FedRAMP 20x Class C can be pursued
without an agency sponsor." An **assumption** is a judgment: "We will close one
federal deal within a year." The fact checker checks claims and never checks
assumptions; it records them with their owner. Do not write a judgment as a claim to
make it look checked.

## Leave it blank rather than guess

Any cost, probability or assumption value can be `null` while its owner finds it. The
run then:

- stops before any math, and computes no expected value or NPV;
- lists every blank: cost lines as **Unanchored**, probabilities and values as
  **Missing**;
- still fact-checks the claims, and checks each leveraged service against the
  Marketplace;
- writes `missing-inputs.md` with the full list.

The listing comes from `schemas.intake`, which names every null in the record. It also
reports a claim, option, ask or evidence entry whose text YAML cut at an unquoted
comma (put the whole value in quotes); the fact check still reads such a claim whole.

The [Fernhill walkthrough](../walkthroughs/fernhill-missing-inputs.md) shows this.
