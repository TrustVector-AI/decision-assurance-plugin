# Scoring changes

A change here can turn a pass into a fail (or back) without any change to a verdict
label or to the skill being scored. Runs scored under different versions are not
compared as like for like: `scripts.eval_score` prints the version on every result,
the score history records it, and the trend says so when it changed between runs.

## 2026-12-06 (maintainer)

Verdict labels unchanged. What counts as a pass changed for two cases:

| Case | Verdict key (unchanged) | Added check | Effect on earlier runs |
| --- | --- | --- | --- |
| 5 (Moderate baseline "325 controls") | Outdated | The rationale must give the date of the dated evidence (`rationale_mentions: ["2023"]`): the 2023 Rev. 5 transition deck is evidence that 325 was replaced, not a statement of today's count. If the deck cannot be read in the run, the verdict is Unverifiable and is recorded as a miss (no blocked exemption). | An Outdated verdict whose rationale gives no date now fails. |
| 7 ("now called FedRAMP Certification") | Supported | The rationale must say that FedRAMP renamed its own authorization and that an agency ATO is not renamed (`rationale_mentions: ["agency"]`). | A Supported verdict whose rationale does not mention the agency ATO now fails. |

Earlier runs (`evals/results/2026-12-05*.md`, entries in `evals/history.jsonl` without
a `scoring_version`) were scored without these checks.
