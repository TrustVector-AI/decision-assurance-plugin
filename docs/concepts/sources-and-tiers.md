# Sources and tiers

The plugin decides what is true from official sources only, fetched during the run.
Every source has a tier, and the tier decides what it can support.

## The five tiers

| Tier | What it is | Examples | Can it support a claim on its own? |
| --- | --- | --- | --- |
| T1 Law and regulation | Statute, regulation | 44 U.S.C. §§3607–3616 (FedRAMP Authorization Act), 32 CFR Part 170 (CMMC), UK GDPR | Yes |
| T2 Binding policy | Policy that binds those it applies to | OMB memos and circulars, FedRAMP Consolidated Rules, NIST SP 800-53r5; a standard, for claims about what it requires of those certifying to it | Yes |
| T3 Official program guidance | Program sites, FAQs, notices, marketplaces | fedramp.gov notices, the FedRAMP Marketplace, cyber.gov.au IRAP pages, ICO guidance | Yes, if current |
| T4 Oversight | Auditors of government | GAO, Inspectors General, CRS | Yes for what they found; never for what is required |
| T5 Industry | Everyone else | Vendor blogs, consultancies, assessors' marketing, law firm alerts, press | Never. Context only |

A requirement claim needs T1, T2 or T3. A T5 page can help explain or find the right
section, but a verdict never rests on it alone, however authoritative it sounds.

Two other kinds of entry support numbers, not requirements: **rate anchors** (BLS
wage data, GSA CALC+ labor rates) and **method** sources (the GAO Cost Estimating
Guide, AACE estimate classes).
A regulatory or process claim cannot rest on a `rate-anchor` or `method` entry
(`rate-or-method-source`). A numeric or methodology claim that rests on one records
tier `T4`.

## The source registry

`references/source-registry.yaml` lists the official sources the fact checker starts
from: each with its URL, tier, topics, and the version label and short quotes read on
the date it was last verified. The registry says **where to look, not what is true**.
A verdict always rests on the page as fetched in the run, never on the registry's
notes.

- `/decision-assurance:registry-refresh` re-fetches every entry and reports what
  changed or broke. A changed source is never accepted without your review.
- Add-on [libraries](../libraries.md) add entries for other frameworks.
- The format is in [REGISTRY_FORMAT.md](../../references/REGISTRY_FORMAT.md).

## Machine-readable records come first

Some programs publish their rules as data. Where they do, the plugin reads the data,
not the web page:

- **FedRAMP Consolidated Rules.** A claim about what a FedRAMP rule requires (MUST,
  SHOULD, MAY, a timeframe, who it applies to) rests on the rule's JSON record,
  downloaded from fedramp.gov in the run. FedRAMP's own instructions for agents say:
  "Use narrative pages to explain the process and JSON records to establish
  obligations." A narrative page alone never makes an obligation *Supported*.
- **ASD ISM.** A claim about an ISM control rests on the ISM OSCAL catalog from
  cyber.gov.au, at the release you have pinned. ASD's GitHub mirror signals that a
  new release exists. It may be cited only as a marked fallback, at a pinned
  release, when cyber.gov.au cannot be reached, and such a verdict waits on your
  confirmation.

## Superseded pages

Search engines still rank some retired pages first: legacy FedRAMP playbook pages, the
retired JAB P-ATO path, Rev4 control counts. A claim that matches only a superseded
version is marked *Outdated*, and the report cites the current source and both dates.

## Copies you supply

Some sources cannot be fetched: ISO standards and some AICPA material are sold, and a
few official sites only render in a browser. Their entries are marked `user_copy`. You
may supply a copy you are entitled to use; a verdict that rests on it names the
edition printed on it and waits for your confirmation. See
[Add-on libraries](../libraries.md#copies-you-supply).
