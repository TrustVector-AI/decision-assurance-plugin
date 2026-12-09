# Walkthrough: checking a sales deck's compliance claims

> **Fictional example.** Quarry Health and its sales deck are invented
> ([PERSONAS.md](../../PERSONAS.md)). The official sources quoted are real, as they
> read on 2026-12-09 (UTC), the date the report carries, and may have changed since.

**Shows:** asking in plain words (no command), the add-on libraries, a claim made
*Outdated* by a change in the law, a *Disputed* verdict when the independent re-check
disagrees, and what happens when the governing text is sold.

## The situation

Quarry Health's sales deck makes six statements. The Head of Compliance wants each one
checked before the deck goes to clinics in the UK and the EU. The statements are in
[`examples/quarry/decision.yaml`](../../examples/quarry/decision.yaml), a claims-only
record:

| | Claim |
| --- | --- |
| C1 | SOC 2 requires multi-factor authentication for every user account. |
| C2 | Security is the only Trust Services Category that every SOC 2 examination must include. |
| C3 | A SOC 2 Type 2 report covers how controls operated over a period of time, not only at one date. |
| C4 | ISO/IEC 27001:2022 Annex A lists 93 controls. |
| C5 | Under the UK GDPR, a reportable personal data breach must be reported to the ICO within 72 hours of becoming aware of it, where feasible. |
| C6 | The EU AI Act's obligations for high-risk AI systems listed in Annex III apply from 2 August 2026. |

## 1. Turn on the libraries

SOC 2, ISO, the UK GDPR and the EU AI Act are add-on libraries. Turn them on once:

```bash
uv run python -m scripts.libraries enable soc2 iso-27001 gdpr eu-ai-act
```

or run `/decision-assurance:setup libraries` and pick them.

## 2. Ask

No command is needed. In a Claude Code session started in a working folder:

```text
Our sales deck makes the compliance statements in examples/quarry/decision.yaml.
Before we send it out, are they accurate? Write the results to reports/ here.
```

Claude recognises a compliance fact check and loads the **fact-check** skill by itself.
The skill reads the record, routes each claim to official sources, fetches them, and
saves each page under `reports/quarry-sales-deck-claims/fetched/`. For the two claims
whose verdict rests on a page, an independent subagent re-checks the claim without
seeing the first reasoning, and its reply is saved under `recheck/`.

## 3. What came back

From [`factcheck.md`](../../examples/quarry/sample-output/factcheck.md):

| | Verdict | Why |
| --- | --- | --- |
| C6 | **Outdated** | The European Commission's AI Act page (T3) says the Annex III rules "have been extended to 2 December 2027", by an amendment that entered into force on 27 July 2026. The deck uses the earlier date. The re-check also returned *Outdated*. |
| C5 | **Disputed** | UK GDPR Article 33 (legislation.gov.uk, T1) says "where feasible, not later than 72 hours after having become aware of it". The first reading was *Supported*. The independent re-check returned *Partially supported*: since 30 September 2026 the article names "the Commission" as the regulator, not the ICO, and the claim leaves out "without undue delay". The two readings differ, so the verdict is *Disputed* and waits on you. |
| C1, C2 | Unverifiable | Both turn on the text of the AICPA Trust Services Criteria, which is not public, and no copy was supplied. The public AICPA pages that were fetched say nothing about multi-factor authentication and do not say which categories an examination must include. |
| C3 | Unverifiable | The AICPA SOC 2 guide is sold, and no copy was supplied. |
| C4 | Unverifiable | ISO/IEC 27001 is sold. iso.org answered the fetch with HTTP 403, and no copy was supplied. |

The report's own count is "1 Outdated, 1 Disputed, 4 Unverifiable, 0 Supported".
Each verdict that rests on a page (C5 and C6) has a quote of 25 words or fewer, the
source's version label, the date checked, the saved file it was copied from and a
suggested wording. The others say what is missing and where the copy would go.

## 4. Things to notice

- **A disagreement is not averaged away.** C5 is the feature working. The re-check
  agent sees only the claim and the URL, never the first reading. Its reply is saved
  ([`recheck/C5.json`](../../examples/quarry/sample-output/recheck/C5.json)) and the
  self-check reads it: a reply with another verdict means the verdict is *Disputed*,
  whichever reading looks more convincing. The report then sets out what both
  readings agree on, where they differ (the regulator's name), what neither page
  settles, and a sentence both readings support. A person decides. For C6 the two
  readings agreed ([`recheck/C6.json`](../../examples/quarry/sample-output/recheck/C6.json)),
  and it is the only claim the verification log lists as machine-checked.
- **It did not answer from memory.** A count of controls in a standard is the kind of
  fact a model will happily recite. The plugin marked C4 *Unverifiable*, because it
  could not read the standard, and it does not say whether the deck's number is right.
- **It found the change in the law.** The EU AI Act claim was correct when the deck
  was first written. The live fetch found the amendment.
- **It said when it fell back.** EUR-Lex (the T1 legal text) returned an empty response
  to automated fetches, so C6 rests on the Commission's own page (T3). The report
  says so, and says to read Article 113 on EUR-Lex before citing the law itself.
- **It asked for what only you can supply.** The report lists the exact file names
  for the AICPA and ISO copies.

## 5. Supplying the paid texts

If Quarry holds licensed copies, save them in the state folder:

```text
<state folder>/library-copies/soc2/aicpa-tsc-2017.pdf     # C1, C2
<state folder>/library-copies/soc2/aicpa-soc2-guide.pdf   # C3
<state folder>/library-copies/iso-27001/iso-27001.pdf     # C4
```

`uv run python -m scripts.libraries copies` confirms they are found. Run the check
again: verdicts on those claims now rest on your copies, name the edition printed on
them, and wait for your confirmation.

## Files

[`examples/quarry/sample-output/`](../../examples/quarry/sample-output/):
`factcheck.md`, `factcheck.json`, and `recheck/` (the independent re-check's replies
for C5 and C6). The report is dated "Sources checked on 2026-12-09"; the record's
own date (`as_of`) is 2026-12-08. The fetched pages are left out of the repository; a
run saves them under `fetched/`.
