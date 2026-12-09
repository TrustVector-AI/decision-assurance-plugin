# ASD ISM OSCAL: what the sources say

Read on 2026-12-05. **Every cyber.gov.au request failed**, from WebFetch (timeouts)
and from this machine's scripts (the connection is accepted and then stalls or is
reset). So everything here comes from the GitHub mirror,
`github.com/AustralianCyberSecurityCentre/ism-oscal`: its README, its releases page
and feed, and the catalog and resolved profile catalog files at tags `v2026.06.18`
and `v2026.09.4`. The cyber.gov.au URLs below are quoted from links inside the
mirror's files. **None of them has been fetched.** Where a point is not in those
sources, this file says "not documented".

## Authoritative source and mirror

The mirror's README: "A mirror of ISM OSCAL documents. The authoritative source can
be found at https://www.cyber.gov.au/ism/oscal". The mirror is used here to detect a
release and, when cyber.gov.au cannot be reached, for a diff marked as the mirror's.
Since the user's decision of 2026-12-07 it is also a citable fallback: the user may pin a mirror
copy (`pin --from-mirror`; only for a copy that `ism_diff fetch --mirror` downloaded; a
file placed in `mirror/` by hand is refused), and `ism_diff show` cites it only when cyber.gov.au cannot
be read, with the verdict waiting on the user's confirmation.

## Release versions

- Tags have the form `vYYYY.MM.D`: the last number is not zero-padded
  (`v2026.09.4`, `v2026.06.18`). The catalog's `metadata.version` is the tag without
  the `v`.
- Newest on 2026-12-05: `v2026.09.4` (feed timestamp 2026-09-03T23:51:36Z), then
  `v2026.06.18` and `v2026.03.24`.
- A quarter can have patch releases: `v2025.09.10`, `v2025.09.15` and `v2025.10.8`
  are all described as based on the September 2025 ISM.
- What the last number means is not documented.

## Artifact URLs on cyber.gov.au (from links in the files; not fetched)

- Versioned: `https://www.cyber.gov.au/ism/oscal/v2026.09.4/artifacts/ISM_catalog.json`
- Latest: `https://www.cyber.gov.au/ism/oscal/latest-version/artifacts/ISM_catalog.json`
- The README gives only the landing page and no download pattern.
- Whether cyber.gov.au serves the resolved profile catalogs under the same
  `artifacts/` path is not documented. `ism_diff.py` assumes it does and records an
  error for any file that is not there.

On the mirror the files sit at the repository root at each tag, not as release
assets: `https://raw.githubusercontent.com/AustralianCyberSecurityCentre/ism-oscal/<tag>/<file>`.

## Files

- **Catalog:** `ISM_catalog.json` (also `.xml`, `.yaml`). OSCAL 1.1.2.
- **Per baseline:** `ISM_<NAME>-baseline_profile.json` and
  `ISM_<NAME>-baseline-resolved-profile_catalog.json`, where `<NAME>` is
  `NON_CLASSIFIED`, `OFFICIAL_SENSITIVE`, `PROTECTED`, `SECRET`, `TOP_SECRET`,
  `E8_ML1`, `E8_ML2` or `E8_ML3`. The README describes them as "illustrative OSCAL
  profiles and OSCAL resolved profile catalogs for each ISM control's applicability"
  and Essential Eight maturity level.
- The file set was different at old tags (the oldest listing showed `ISM_ALL-*` and
  `ISM_OFFICIAL-*`), so a diff of old releases cannot assume today's names.

## Catalog structure

- Root key `catalog`, with `uuid`, `metadata`, `groups`, `back-matter`. The `uuid`
  changes every release, so it cannot match releases.
- Groups nest three deep (guideline, section, topic) and have **no id**, only a
  `title` and a positional `sort-id`. A control's place can only be recorded by
  group titles.
- Controls: `class` `ISM-control` with ids like `ism-1565` (leading zeros kept:
  `ism-0457`); the title is just `Control: ism-1565`. The cyber security principles
  are `class` `ISM-principle` with ids like `ism-principle-gov-01`.
- Statement text: one part with `name` `statement`; the text is in `prose`.
- ISM-specific props use namespace `https://cyber.gov.au/ns/ism/oscal/3.0`:
  `revision` (a number as a string), `updated` (`Sep-26`), `applicability` (repeated,
  one per value from `NC`, `OS`, `P`, `S`, `TS`) and `essential-eight-applicability`
  (repeated, `ML1` to `ML3`, on some controls only).
- What the codes stand for is not spelled out. Checked against the data instead: in
  both `v2026.06.18` and `v2026.09.4`, each resolved profile catalog holds exactly
  the controls whose props carry the matching code (`P` and the PROTECTED file, and so
  on for all eight). `ism_diff.py` repeats that check in every diff.

Counted in the mirror's files: 1,150 controls and principles in `v2026.06.18` and
1,192 in `v2026.09.4`.

## Licence

The README: "© Commonwealth of Australia 2024." and Creative Commons Attribution 4.0
International, excluding the Coat of Arms and the ASD logo.

## Not confirmed

- Anything on cyber.gov.au, including whether its artifacts are byte-identical to
  the mirror's.
- The meaning of the tag's last number.
- Whether old releases can be diffed with today's file names.
