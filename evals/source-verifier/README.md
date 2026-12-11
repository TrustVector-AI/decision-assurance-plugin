# Why the source-verifier never sees the primary checker's reasoning

The Fact Checker reads a claim, fetches a source and reaches a verdict. For
high-stakes claims (every numeric claim, every deadline, anything flagged
`high_stakes`) a second agent, `source-verifier`, checks the same claim against the
same URL. It is given two things only: the claim text and the URL.

One kind of verdict rests on two pages. *Outdated* says that an earlier version
matched the claim and the current text does not. A verifier sent only the current
page cannot see the earlier one, so it answers *Contradicted* every time, and the
verdict becomes *Disputed* for want of evidence, not because two readers disagreed.
So for an Outdated verdict the verifier is given both addresses, without being told
which is which. When one of them is a file a fetch cannot return as text (a
workbook), it is also given the text taken out of that file, saved by itself as
`doc-<short name>.txt`. That file holds the source's words and nothing of the first
checker's, as the rule record file does.

It is not given the first verdict, the quote the first checker chose, or any of the
reasoning. That is deliberate.

- **A second reader who has seen the first answer tends to confirm it.** Shown a
  verdict and a supporting quote, a reviewer looks for reasons the verdict is right.
  The same mistake then passes twice, and the "independent" check adds confidence
  without adding evidence.
- **Two independent readings that agree are real evidence.** If both arrive at the
  same verdict from the page alone, a misreading is less likely.
- **Disagreement is the useful signal.** When the two readings differ, the verdict
  becomes *Disputed* and goes to the user. The tool does not pick a winner, average the
  two, or ask the verifier to reconsider.
- **A fresh context has nothing to be loyal to.** The verifier has no decision
  record, no deal context and no stake in the plan, so it has no reason to prefer the
  answer that keeps the plan intact.

The verifier may search the same official domain for a newer page that supersedes
the URL it was given, and must say so if it finds one. This is how a claim checked
against a stale page gets caught.

## Running the fixture

`fixture.yaml` holds three cases. For each one, dispatch the `source-verifier` agent
with only `claim` and `url`, then check its JSON reply against `pass_if`.

| Case | What it tests |
| --- | --- |
| sv-1 | A plain contradiction on a notice page |
| sv-2 | A deadline claim against the deadlines page |
| sv-3 | A page that does not address the claim must give Unverifiable, never a guess |

The expected verdicts were confirmed on the `confirmed_on` date. They are only as
current as that date: re-confirm them when `registry_check` reports that
`fedramp-notices` or `fedramp-deadlines` changed.

Do not paste `expected_verdict`, `confirmed_quote` or this README into the agent's
prompt. Doing so defeats the test.
