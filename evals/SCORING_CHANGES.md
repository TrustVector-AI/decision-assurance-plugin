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


## 2026-12-10 (maintainer)

Verdict labels and answer keys unchanged. Two changes to how self-check findings reach
a case:

- These findings now fail a case whatever its label, because each means the saved text
  a verdict names is not the cited source's, or cannot be shown to be what was read:
  `fetch-hash-missing`, `fetch-hash-mismatch`, `quote-from-another-source`,
  `fetch-file-for-another-source`, `extracted-text-unverified`,
  `extracted-text-differs`, `paraphrase-quote-not-in-rule`,
  `paraphrase-rule-not-saved`, `term-check-not-saved` and `term-check-mismatch`.
  Before, they were dropped without a word.
- A finding about several claims (`claims E5, E6`) or about part of a claim
  (`claim E5, term '...'`) now reaches each claim it names; before, only findings
  placed exactly `claim <id>` did. Any code in neither list is shown beside the case
  as "unclassified" and does not change its result.

Effect on earlier runs: a case that passed with one of these findings present now
fails. Runs scored under 2026-12-06 are not comparable like for like.

## 2026-12-11 (maintainer, with the user's approval of 2026-12-10)

- `fallback-unconfirmed` now fails a case whatever its label: a verdict read from a
  stand-in source (ASD's ISM mirror) must wait on the user's confirmation.
- Case 18's answer key changed from Unverifiable to Supported. The user pinned ISM
  release v2026.09.4 on 2026-12-07, which the key's own notes said would require it to
  be re-confirmed, and re-confirmed it on 2026-12-10 (recorded under "[Approver]"). The
  decision was made after the run of 2026-12-11-r2 was scored, on the key's stated
  condition, not on that run's verdict alone.

Effect on earlier runs: a run that returned Unverifiable for case 18 now fails it.

## 2026-12-12 (maintainer, with the user's approval of 2026-12-11)

Verdict labels and answer keys unchanged.

- A case marked `if_source_unreachable: blocked` that comes back Unverifiable is left out
  as blocked only when the verdict records a failed attempt to read the source in its new
  `fetch_failures` list (`refused`, `not-found`, `timeout`, `empty` or `error`;
  `not-allowed`, a limit of the script, does not count). Before, any Unverifiable verdict
  on such a case was taken as blocked, so a checker that read the page and still returned
  Unverifiable (run 2026-12-11-r3, case 21) was left out instead of failed.

Effect on earlier runs: no earlier verdict has `fetch_failures`, so every earlier
"blocked" case (9 and 21) would now fail. Runs scored under 2026-12-11 are not comparable
like for like.

## S5 (maintainer, 2026-12-11, with the user's approval of the reliability report)

Versions are counters from here on: a version named by a date was written a day early
once (2026-12-12 on 11 December). The four before are S1 = 2026-12-06, S2 = 2026-12-10,
S3 = 2026-12-11 and S4 = 2026-12-12. Verdict labels and answer keys unchanged.

- **Status table (fact-check step 6b).** A verdict that records `status_facts` must carry
  the label `scripts.status_rule` gives for them. These findings now fail a case whatever
  its label: `status-verdict-mismatch` (label is not the row's), `status-row-mismatch`
  (`decided_by` is not the row the fields fit), `status-unconfirmed` (rows T3 and T4
  without `needs user confirmation`) and `future-tense-in-effect` (a "will" sentence
  recorded as in effect).
- **Concept sets.** A `rationale_mentions` entry may now be a concept set fixed in the key
  before a run (`{concept, any: [regex, ...]}`); a plain string is still a literal. The
  keys of cases 7 and 21 still hold literals: changing them is the user's decision and
  waits on it.
- **Key hash.** Every result carries a hash of the answer key, the scorer and this
  version; `scripts.eval_run` records it before the first process starts, and
  `scripts.eval_trials` says if it changed during the run.
- **Trials.** `scripts.eval_trials` scores k trials per case. Infra errors and contaminated
  trials are neither pass nor fail; a run with more than 10% of them is incomplete.

Effect on earlier runs: no earlier verdict has `status_facts`, so S4 and S5 give the same
result on every run on record.
