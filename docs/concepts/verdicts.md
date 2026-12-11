# Verdicts

Every claim the fact checker reads gets one verdict.

| Verdict | Means | What to do |
| --- | --- | --- |
| **Supported** | The official source says what the claim says, at the same scope, as of the record's date | Cite it |
| **Partially supported** | True in part: the claim goes beyond the source, or its scope, level, path or wording differs (a claim about part of what the source covers is Supported) | Rewrite the claim to match the source; the rationale gives the narrower sentence the source does support |
| **Contradicted** | The current official source says otherwise | Fix it before it reaches leadership |
| **Outdated** | It was true under a superseded version, or until a change the source dates before the record's date | Replace it with the current rule; the report cites both dates |
| **Disputed** | The first check and the independent re-check disagree | Read both readings and decide |
| **Unverifiable** | The fetch failed, the page does not address it, the source is not public, or only an industry source exists | Treat it as an assumption, supply the source, or drop it |
| **Assumption-owned** | Not a checkable fact: a judgment with an owner | Carry it into the assumption register |

## What a verdict carries

Supported, Partially supported, Contradicted and Outdated each need:

- the **URL** that was fetched and the **time** of the fetch (UTC);
- the source's own **version label** (a release number, a "last updated" date);
- a **quote** of 25 words or fewer, copied from the page as saved in the run;
- a **rationale** in plain words comparing the claim with the quote.

A report that breaks these rules fails validation, and the self-check looks for each
quote in the saved page.

## Waiting on you

Some verdicts carry `check_status: needs user confirmation`. That happens when:

- the verdict is **Disputed**, **Unverifiable** or **Partially supported**;
- the source has changed since the registry last verified it (a pinned quote is gone
  from a page fetched in full);
- the verdict rests on a copy you supplied, which nobody checked against the
  publisher;
- the verdict rests on ASD's GitHub mirror of the ISM, because cyber.gov.au could not
  be read;
- two saved fetches of one page gave different words for the governing passage;
- a check for a newer release failed;
- a claim says a FedRAMP obligation is already in force and only some of the rule's
  dates have arrived;
- a claim is a faithful paraphrase of a rule, not its wording.

The summary lists them. The verification log in `factcheck.md` puts every claim and
assumption under one of three headings: machine-checked, needs user confirmation, or
assumption. The plugin does not record your confirmation; the status tells you what
to look at before you rely on the report.

The fact-check report records a hash of each claim's text (`claim_text_sha256`). If
you reword a claim after it was checked, the summary lists it as not checked and does
not show the old verdict: check it again.

## The independent re-check

For high-stakes claims, a separate subagent (`source-verifier`) re-checks the claim
against one official URL. It sees only the claim and the URL, never the first
checker's reasoning. An *Outdated* verdict rests on two pages, the current one and
the one that shows the earlier state, so the subagent is given both addresses (and,
for a workbook or other file it cannot fetch as text, the text taken out of that
file). It is still told nothing of the first reading. If the two disagree, the verdict becomes *Disputed* and goes to
you. `/assure --fast` skips the re-check: the summary and the brief open with a
banner saying so, and the fact-check report says the re-check was skipped. High-stakes
means a numeric claim, a claim about a date or deadline, or a claim marked
`high_stakes: true`; an *Unverifiable* claim has no page to re-check.

## Fail closed

When anything is in doubt (a fetch fails, a proxy blocks it, the text is ambiguous,
or the words to be quoted appear only in the fetch tool's own summary of a page),
the verdict is *Unverifiable*. The plugin never downgrades to a guess.

Two saved fetches of one page that give different words for the governing passage
are handled differently: the verdict the saved page supports is kept, it is marked
`fetches_differ`, the rationale says what each reply gave, and it waits on you.
