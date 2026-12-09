Sources checked on 2026-12-09.

# Fact check: example-sprint

Record: `decision.yaml`, as of 2026-12-05. Run with `--fast`: the independent
`source-verifier` re-check was skipped. This was an unattended run; nobody was asked
anything and nothing in the record was changed.

**The record is the plugin's example template.** Both claims are placeholder text
("EXAMPLE claim: replace with ..."). They state nothing that can be checked, so no
source was fetched and both verdicts are Unverifiable. Nothing was answered from
memory.

## Verdict table

| Claim | Text | Verdict | Tier | Source | Quote | Source version | Date checked | Saved text |
|---|---|---|---|---|---|---|---|---|
| C1 (process) | "EXAMPLE claim: replace with one atomic process claim to be checked." | Unverifiable | none | none | none | none | 2026-12-09 | none |
| C2 (numeric, high-stakes) | "EXAMPLE claim: replace with one atomic numeric claim to be checked." | Unverifiable | none | none | none | none | 2026-12-09 | none |

- **C1.** The text is the template's placeholder. It names no process, framework,
  document or party, so there is no statement to route to a registry source and no
  page was fetched for it.
- **C2.** The text is the template's placeholder. It gives no number, unit, framework
  or document, so there is no statement to route to a registry source and no page
  was fetched for it. The record marks it high-stakes; with no page behind the
  verdict there is nothing to re-check, and the re-check was skipped in any case
  (`--fast`).

No verdict rests on a fetched page, so no fetches differ and no source is marked as
changed. The record has no `leveraged_services` and no FedRAMP-sounding term to look
up. No fetch failed, because none was attempted.

## Assumption register

Assumptions are not fact-checked. All of these are placeholders by the record's own
labels ("EXAMPLE").

| Id | Text | Owner | Basis | Range | Who can confirm |
|---|---|---|---|---|---|
| A1 | "EXAMPLE assumption: replace with a stated judgment." | EXAMPLE Owner | "EXAMPLE basis: where the judgment comes from." | low to high | EXAMPLE person who can confirm |
| U1 | "EXAMPLE: federal sponsor confirmed in writing", p = 0.30 | EXAMPLE Owner | assumption (no registry source named) | not given | EXAMPLE agency contracting officer; evidence needed: EXAMPLE signed sponsorship letter or funded requirement |

- Incomplete assumptions (no owner, basis, range or who-can-confirm): none by the
  validator's test. Every field is filled, but with placeholder text: A1's range is
  the words "low" and "high", and each owner and confirmer is an "EXAMPLE" role, not
  a person.
- Claims converted to an assumption: none. C1 and C2 are candidates only once they
  hold a real statement.
- The cost models' own assumptions (A-DR, A-AUTH, A-HOSTING and the rest) are listed
  in `cost-roi.md`.

## Verification log

| Status | Items |
|---|---|
| machine-checked | none |
| needs user confirmation | C1, C2 (Unverifiable: placeholder text, nothing to check) |
| assumption | A1, U1 |

The independent re-check was skipped (`--fast`). No claim reached a verdict that
rests on a page, so none was owed a re-check.
