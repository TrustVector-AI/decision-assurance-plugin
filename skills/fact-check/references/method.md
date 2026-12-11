# Fact Checker method

## Source authority tiers

| Tier | What it is | Examples | Can stand alone as support? |
| --- | --- | --- | --- |
| T1 Law and regulation | Statute, CFR | 44 U.S.C. §§3607–3616 (FedRAMP Authorization Act), 32 CFR Part 170 (CMMC), DFARS 252.204-7012 | Yes |
| T2 Binding policy | OMB memos and circulars, FedRAMP rules, NIST publications cited by law | OMB M-24-15, OMB A-130, FedRAMP Consolidated Rules 2026, NIST SP 800-53r5 | Yes |
| T3 Official program guidance | Program sites, FAQs, notices, marketplace | fedramp.gov notices, help.fedramp.gov, cyber.gov.au IRAP pages | Yes, if current |
| T4 Oversight | GAO, Inspectors General, CRS | GAO-24-106591 | Yes, for findings; not for requirements |
| T5 Industry | Vendors, 3PAOs, law firm alerts, press | Vendor cost guides, client alerts | Never; context only |

The registry also holds two non-tier kinds of entry. `rate-anchor` entries (BLS OEWS,
GSA CALC+) support rates, not requirements. `method` entries (AACE 18R-97) support
an estimating method, not a requirement.
A regulatory or process claim cannot rest on a `rate-anchor` or `method` entry
(`rate-or-method-source`). A numeric or methodology claim that rests on one records
tier `T4`.

Regulatory Watch adds two more kinds, and neither can be the source of a verdict:

- `T2-derived`: generated from a T2 source, such as the Markdown built from the
  FedRAMP rules JSON. Read it to find a rule; cite the T2 source it came from.
- `detection-only`: a feed used to notice that something changed. Never cited.
- Add-on libraries (`libraries/`) use the same tiers. A standard is T2 for claims about
  what it requires of those certifying to it, never for what the law requires. An entry
  with `user_copy: true` may rest on the user's own copy, read in the run; the verdict
  then waits on the user's confirmation.
- A source with `fallback_for` stands in for the authoritative entry it names when
  that entry cannot be reached: ASD's GitHub mirror of the ISM OSCAL files (T3) for
  cyber.gov.au. It is cited only then, and every verdict on it waits on the user's
  confirmation.

`schemas.validate factcheck` rejects a report whose verdict names either kind as its
source, or whose page is one of their URLs whatever `source_id` says.

## FedRAMP rule obligations rest on a JSON record

FedRAMP's instructions for agents (registry entry `fedramp-agents-guide`): "Use
narrative pages to explain the process and JSON records to establish obligations."

| The claim says | It rests on | Cited as |
| --- | --- | --- |
| What a rule requires: MUST, SHOULD, MAY; a rule's timeframe or effective date; the class or path a rule applies to | One JSON record, from the provider profile when the certification type and class are both known, otherwise from the complete rules (`fedramp-latest-rules`, T2) | Release with last_updated, rule ID, JSON path, file, date retrieved. Example: "CR26.v33 (last_updated 2026-12-03), rule FRC-APP-MLF, path FRR.FRC.data.all.APP.FRC-APP-MLF, file fedramp-consolidated-rules.json, retrieved 2026-12-06" |
| A term's meaning | The definitions file of the same release | Definition ID and path, shown with the rule |
| How a process works | A narrative page, found through llms.txt or llms-full.txt | The page's published URL |
| A program date announced by a notice | The notice or deadlines page | As any fetched page |

- A narrative page alone never makes an obligation Supported. With no record, the
  verdict is Unverifiable. `schemas.validate factcheck` rejects `rule_obligation:
  true` with a verdict that asserts a source and no `rule`.
- Files used together must report one release (`info.meta.baseline` + ".v" +
  `info.version`, with `info.last_updated`). The lookup refuses a mixed set.
- If a narrative page and the record disagree, the verdict comes from the record and
  the rationale carries a "Narrative/JSON difference" note naming the page URL and
  the rule.
- FedRAMP's own example writes the path as `.FRR.AFC.data.all.CSO["AFC-CSO-INB"]`
  (jq form). This project cites the dotted form and keeps the jq form in the saved
  lookup (`jq_path`).

The tier on a verdict is the tier the registry gives the entry the page belongs to.
It is looked up, not judged: `schemas.validate factcheck` rejects a verdict whose
tier differs from its registry entry's, whose page is not on one of that entry's
hosts, or that is Supported or Partially supported from a page another entry lists
under `supersedes`.

Rules that follow from the table:

- A claim that something is **required** needs T1, T2 or T3 text. A T4 report saying
  that a requirement exists is a lead: fetch the T1–T3 source it names and cite that.
- A claim about what an oversight body **found** can rest on T4.
- A T5 source never supports a verdict of Supported, Partially supported,
  Contradicted or Outdated. The Verdict schema rejects it.

## Verdict taxonomy

| Verdict | Meaning | Action |
| --- | --- | --- |
| Supported | Official text (T1–T3 for a requirement; T4 for what an oversight body found) says what the claim says, at the right scope, as of the as-of date | Cite it |
| Partially supported | True in part; scope, level or path differs | Rewrite the claim to match the source |
| Contradicted | Current official text says otherwise | Fix it before it reaches the brief |
| Outdated | It was true under a superseded version | Replace it with the current rule and cite both dates |
| Disputed | The primary check and the independent re-check disagree | The user reviews both readings |
| Unverifiable | No T1–T4 source found, or fetch failed | Treat it as an assumption, or drop it |
| Assumption-owned | The user's stated judgment, with owner, basis and range | Carry it into the assumption register |

In `factcheck.json` the last verdict is written `Assumption-owned`.

## Choosing between close verdicts

- **Contradicted or Outdated?** If the claim matched an earlier version of the rule
  (a superseded page, a retired path, an older revision's count), it is Outdated:
  cite the current text and say what it replaced. If it was never what the source
  said, it is Contradicted.
  - The earlier state must be shown by a page fetched in this run. Either an older
    page or document says what the claim says, or a current page gives a **dated
    change** (a timeline row, a notice, a changelog entry) that says when the state
    the claim describes ended, on a date before the as-of date: "pipeline opens" on
    31 August shows that until then there was no pipeline.
  - Judge the earlier state as you judge scope: the page must show the state the
    claim describes, not repeat the claim's words.
  - A claim worded "still", "not yet" or "no longer" says that a state continues. When
    a fetched page dates its end before the as-of date, the claim is Outdated.
  - If nothing fetched in this run shows that the claim's state ever held, it is
    Contradicted.
- **Supported or Partially supported?** Compare scope words one by one. If the claim
  says "must" and the source says "should", or the claim says "track" and the source
  says "report", or the claim covers all paths and the source names one, it is
  Partially supported. Say exactly which word differs.
  - **The direction matters.** A claim about part of what the source covers (one
    path, where the source says all paths) says less than the source, not something
    else. It is Supported when the source's statement holds for that part, and the
    rationale says that the source covers more.
  - It is Partially supported only when the claim says or plainly implies that the
    part is all there is ("only", "just", "unlike the others", "specific to").
- **Unverifiable or Contradicted?** A page that does not address the claim is
  Unverifiable. Silence is not contradiction.

## What must be on every evidence verdict

Supported, Partially supported, Contradicted and Outdated each need, from a page
fetched in this run:

| Field | Content |
| --- | --- |
| `url` | The exact URL fetched |
| `quote` | The governing text, verbatim: one unbroken passage, 2 to 25 words, at least 12 characters, no ellipsis |
| `source_version` | The source's own version or date label, as shown |
| `retrieved_at` | Timestamp of the fetch, in UTC with a timezone (`2026-12-05T19:00:00Z`) |
| `tier` | T1–T4, as the registry gives it for `source_id` |
| `source_id` | The registry entry the page belongs to |

A quote or version label that is blank or only punctuation counts as missing. Words
joined by slashes, long dashes or invisible characters are counted as separate words.
Each claim has exactly one verdict.

The report itself carries one more field:

| Field | Content |
| --- | --- |
| `claim_text_sha256` | For each record claim checked, by claim id, the `text_sha256` that `schemas.intake <record> --claims` printed: `{"C1": "sha256:..."}`. The summary uses it to tell when a claim was reworded after its verdict |

`python -m schemas.validate factcheck <file>` rejects a report that breaks any of this.
