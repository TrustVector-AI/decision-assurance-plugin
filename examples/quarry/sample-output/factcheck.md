Sources checked on 2026-12-09.

# Fact check: quarry-sales-deck-claims

Question: "EXAMPLE: Are the compliance statements in Quarry Health's sales deck accurate?"
Claims judged as of 2026-12-08 (the record's `as_of`). The record is complete: no nulls, no cut claims.

**Result: 1 Outdated, 1 Disputed, 4 Unverifiable, 0 Supported.** No claim in the deck is confirmed as written.

This was an unattended run. No step needed a question, so nothing waits on an answer from this run; the record, the registry, the pins and the lessons were not changed. No lessons are in force for this skill. The self-check ran clean (no problems).

How pages were read: this session has no direct fetch tool, so each page was fetched through a fetch agent and its reply saved unedited under `fetched/`. The replies quote the pages in short exact extracts with the agent's own words between them, so every quoted passage was asked for a second time in a separate request (`fetched/second/`), and a quote is used only where both replies give the same words. Fetch times are the UTC time each round of fetches was sent.

## 1. Verdict table

| Claim | Verdict | Tier | Source | Quote | Source version | Date checked | Saved text |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **C6** The EU AI Act's obligations for high-risk AI systems listed in Annex III apply from 2 August 2026. | **Outdated** | T3 | [European Commission, AI Act page](https://digital-strategy.ec.europa.eu/en/policies/regulatory-framework-ai) (`ec-ai-act-policy`) | "have been extended to 2 December 2027" | Last update 27 November 2026 | 2026-12-09 | `ec-ai-act-policy.txt` (530ff91fa335) |
| **C5** Under the UK GDPR, a reportable personal data breach must be reported to the ICO within 72 hours of becoming aware of it, where feasible. | **Disputed** | T1 | [UK GDPR Article 33, legislation.gov.uk](https://www.legislation.gov.uk/eur/2016/679/article/33) (`uk-gdpr`) | "where feasible, not later than 72 hours after having become aware of it" | Latest available (Revised) | 2026-12-09 | `uk-gdpr.txt` (81daf505265c) |
| **C1** SOC 2 requires multi-factor authentication for every user account. | **Unverifiable** | n/a | none read (needs the user's copy of `aicpa-tsc-2017`) | none | n/a | 2026-12-09 | n/a |
| **C2** Security is the only Trust Services Category that every SOC 2 examination must include. | **Unverifiable** | n/a | none read (needs the user's copy of `aicpa-tsc-2017`) | none | n/a | 2026-12-09 | n/a |
| **C3** A SOC 2 Type 2 report covers how controls operated over a period of time, not only at one date. | **Unverifiable** | n/a | none read (needs the user's copy of `aicpa-soc2-guide`) | none | n/a | 2026-12-09 | n/a |
| **C4** ISO/IEC 27001:2022 Annex A lists 93 controls. | **Unverifiable** | n/a | none read (iso.org refused the fetch; needs the user's copy of `iso-27001`) | none | n/a | 2026-12-09 | n/a |

### C6: Outdated (re-checked independently; the verifier also returned Outdated)

- **What the page says.** The Commission's application timeline says the Act "entered into force on 1 August 2024 and became applicable on 2 August 2026, with some exceptions", and lists among the exceptions that the rules for high-risk use cases in certain sensitive areas (Annex III) "have been extended to 2 December 2027" as a result of the AI Omnibus, which the page says entered into force on 27 July 2026. Its high-risk section says the same: starting on 2 December 2027, high-risk AI systems will be subject to strict obligations. Rules for high-risk systems in regulated products (Annex I) run to 2 August 2028.
- **Comparison.** The claim's 2 August 2026 is the Act's general application date, which the page says the Annex III rules were extended from. The claim matches the timeline before the amendment, so it is Outdated, not Contradicted.
- **Fix.** Replace "2 August 2026" with "2 December 2027" and cite the Commission page (Last update 27 November 2026).
- **Limits.** The verdict rests on the Commission's guidance page (T3), not on the law. The regulation itself (`eu-ai-act-regulation`, T1) could not be read: EUR-Lex returned HTTP 202 with an empty body for all nine URL forms tried, covering both the consolidated version of 27/07/2026 and the Official Journal text. So neither the amended Article 113 nor the earlier one was read, and that the earlier Annex III date was 2 August 2026 rests on this page's wording ("extended"). Read Article 113 in the consolidated version on EUR-Lex in a browser before citing the law itself.
- **Registry comparison.** `registry_check` reports `version-not-seen` for `ec-ai-act-policy`: the saved reply gives the "Last update" heading and its date as two strings, so the label could not be matched mechanically to the registry's, which reads the same. The pinned quote is intact.

### C5: Disputed (the primary check and the independent re-check disagree; the user reviews both)

- **What the page says.** UK GDPR Article 33(1), version "Latest available (Revised)", most recent amendment in the page's timeline 30/09/2026: the controller shall, without undue delay and, where feasible, not later than 72 hours after having become aware of it, notify the personal data breach to the Commission, unless the breach is unlikely to result in a risk to the rights and freedoms of natural persons.
- **What both readings agree on.** "Must" against "shall", 72 hours, "where feasible", "becoming aware", and "reportable" against the exception for low-risk breaches all match.
- **Where they differ: the name of the regulator.** The claim says "the ICO". The article says "the Commission"; footnotes on the page say that word was substituted on 30.9.2026 by S.I. 2026/386, and Article 4(A2A), inserted the same day and read in this run, says "the Commission" means the Information Commission.
  - *Primary reading: Supported.* The regulator's own guidance page, fetched in this run ([ico.org.uk, Personal data breaches: a guide](https://ico.org.uk/for-organisations/report-a-breach/personal-data-breach/personal-data-breaches-a-guide/), T3, latest update shown 20 August 2025), still says a notifiable breach is reported "to the ICO" not later than 72 hours after becoming aware of it, and still titles itself "ICO". The claim's name was taken as the regulator's working name.
  - *Independent reading: Partially supported.* The timing is supported, but since 30.9.2026 the text names the recipient as "the Commission", not the Commissioner or ICO, and the claim leaves out "without undue delay".
- **What neither page settles.** No page read says in terms that "the ICO" and "the Information Commission" are the same body, and the ICO page's latest update is earlier than the amendment.
- **A sentence both readings support.** "Under the UK GDPR a controller must notify a personal data breach to the Information Commission without undue delay and, where feasible, not later than 72 hours after becoming aware of it, unless the breach is unlikely to result in a risk to people's rights and freedoms."
- **Registry comparison.** `registry_check` reports `quote-missing` for `uk-gdpr` and `ico-uk-gdpr-guidance`. Their pinned quotes are on the contents page and the guidance index page, which were not fetched, and the pages that were fetched came back as excerpts. This is not evidence of a change; `source_changed` stays false.

### C1 to C4: Unverifiable (no text was read that addresses them)

None of these is confirmed or refuted. Nothing below comes from memory.

- **C1 and C2 (SOC 2 criteria).** The `soc2` library's guidance routes both to the criterion text in the user's copy of the 2017 Trust Services Criteria (`aicpa-tsc-2017`, T2). That copy is not in the copies folder, and the PDF sits behind a free AICPA account. The three public AICPA pages fetched in this run say nothing about multi-factor authentication, and name the five categories without saying which a SOC 2 examination must include. The library's guidance adds, for C1, that SOC 2 has no prescribed set of controls and that a claim naming a control is not Supported unless the criterion names it; that is the test to apply once the copy is supplied, not a verdict.
  - To check: put the criteria PDF at `<state>/library-copies/soc2/aicpa-tsc-2017.pdf` and run the check again.
- **C3 (SOC 2 Type 2).** The guidance routes it to the AICPA SOC 2 guide (`aicpa-soc2-guide`, T3), which is sold; no copy is in the copies folder. Its product page ("Updated as of October 15, 2022") has no sentence on Type 1, Type 2 or a period of time, and a search limited to aicpa-cima.com found no public AICPA page that states it.
  - To check: put the guide at `<state>/library-copies/soc2/aicpa-soc2-guide.pdf` and run the check again.
- **C4 (ISO/IEC 27001 Annex A).** `https://www.iso.org/standard/27001` returned HTTP 403 Forbidden, and no copy of the standard is in the copies folder. ISO sells the text and the registry has no other official source for it. As no page was read, the independent re-check that a numeric claim would otherwise get had nothing to read.
  - To check: put a copy you are entitled to at `<state>/library-copies/iso-27001/iso-27001.pdf` and run the check again.

A verdict that rests on a supplied copy will wait on the user's confirmation, because nobody checks the copy against the publisher.

## 2. Assumption register

The record lists no assumptions and no uncertainties, so the register is empty and none is incomplete.

No claim was converted to an assumption. The four Unverifiable claims are candidates only; the tool does not assign an owner, a basis or a range. For each, the user chooses: supply the copy, state it as an owned assumption, or drop it from the deck.

| Claim | Status | Evidence it still needs | Who could confirm |
| --- | --- | --- | --- |
| C1 | Candidate assumption, no owner | Criterion text in the 2017 Trust Services Criteria | Not given in the record |
| C2 | Candidate assumption, no owner | The same criteria; the SOC 2 guide also bears on it | Not given in the record |
| C3 | Candidate assumption, no owner | The AICPA SOC 2 guide | Not given in the record |
| C4 | Candidate assumption, no owner | ISO/IEC 27001, the edition the deck names | Not given in the record |

## 3. Verification log

This is the "what was verified" note for an AI disclosure.

**machine-checked** (verdict rests on a page fetched in this run, quote confirmed in two saved replies, independently re-checked)

- C6: Outdated. Commission AI Act page, Last update 27 November 2026, fetched 2026-12-09. The law itself (EUR-Lex) was not read.

**needs user confirmation**

- C5: Disputed. Primary reading Supported, independent reading Partially supported; the difference is the regulator's name ("the ICO" in the claim, "the Commission" in Article 33 since 30.9.2026).
- C1: Unverifiable. Needs the user's copy of the Trust Services Criteria.
- C2: Unverifiable. Needs the user's copy of the Trust Services Criteria.
- C3: Unverifiable. Needs the user's copy of the AICPA SOC 2 guide.
- C4: Unverifiable. iso.org returned HTTP 403; needs the user's copy of ISO/IEC 27001.

**assumption**

- None. The record has no assumptions.

### Fetches in this run (UTC)

| Source | Page | Result |
| --- | --- | --- |
| `uk-gdpr` (T1) | legislation.gov.uk, Article 33 and Article 4 | Read 06:05 and 06:07; Article 33 passage read twice |
| `ico-uk-gdpr-guidance` (T3) | ico.org.uk, Personal data breaches: a guide | Read 06:07; context for C5 only |
| `ec-ai-act-policy` (T3) | Commission AI Act page | Read 06:05; timeline passage read twice at 06:07 |
| `eu-ai-act-regulation` (T1) | EUR-Lex, nine URL forms (OJ text and consolidated 27/07/2026) | Failed: HTTP 202, empty body |
| `aicpa-soc-suite`, `aicpa-tsc-2017`, `aicpa-soc2-guide` | Three public AICPA pages | Read 06:05; none addresses C1 to C3 |
| `iso-27001` (T2) | iso.org/standard/27001 | Failed: HTTP 403 Forbidden |

Independent re-checks: C5 (disagreed) and C6 (agreed); replies saved in `recheck/`. Both failed fetches and both re-check results were written to the learning log. The failed replies are kept in `fetched/fetch-failures.txt`.
