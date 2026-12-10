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

## 2026-12-09 (maintainer), written down on 2026-12-10

Version 0.4.0 added six evidence findings that fail a case whatever its verdict:
`recheck-disagrees`, `quote-has-ellipsis`, `quote-too-short`, `fetch-file-mismatch`,
`url-of-another-entry` and `rate-or-method-source`. The scoring version was left at
2026-12-06 and no line was added here at the time. No run was recorded between the two
changes, so every recorded run that says "scoring version 2026-12-06" was scored with
these six checks.

Effect seen: in the first run of 2026-12-10, eight cases with the expected verdict
failed on `fetch-file-mismatch` alone, because each checker had been told to treat its
own subfolder as the fetched folder. `evals/run_evals.md` now says how the folders are
laid out.

