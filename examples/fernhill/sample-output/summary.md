# Decision assurance summary: EXAMPLE: Should Fernhill Docs (fictional) certify its whole product under FedRAMP 20x, or a smaller federal edition without text extraction…

> **RUN STOPPED: inputs are missing.** No cost, NPV, expected value or recommendation was computed, and nothing was filled in. The fact check does not depend on those inputs and is reported below.

Sources checked on 2026-12-09. Decision `fernhill-federal-edition`, as of 2026-12-05, owner Head of Security.

## Recommendation

- None. A recommendation needs the missing inputs; the tool does not supply them.

## What is missing

- Unanchored cost lines: 22 (10 in option A, 12 in option B).
- Missing probabilities: 3 (U1, U2, U3).
- Assumptions needing their owner's values: 6 (A1, A2, A3, A4, A5, A6).
- Items with no one named who can confirm them: 6.
- Other missing inputs: 15. File problems: 3.
- Every item, by file and field: `missing-inputs.md` in this folder.

## Claims that failed or need a human check

- **C2 Partially supported**: A provider must tell FedRAMP about a significant change before it is deployed. (fedramp-latest-rules; CR26.v33 (last_updated 2026-12-03))
- **C3 Partially supported**: A cloud service that only sends notification email can sit outside the boundary… (fedramp-latest-rules; CR26.v33 (last_updated 2026-12-03))
- **C4 Partially supported**: The Consolidated Rules let a provider list a reduced product as a Limited Scope… (fedramp-latest-rules; CR26.v33 (last_updated 2026-12-03))
- **C5 Partially supported**: An independent assessor must check a 20x package before FedRAMP will review it. (fedramp-latest-rules; CR26.v33 (last_updated 2026-12-03))
- Unverifiable: U2.

## Leveraged services without confirmed authorization scope

- 6 of 6. A provider's own page does not confirm scope.
- LS1 Amazon S3 (Amazon Web Services): the Marketplace could not be read; region unspecified; cannot confirm scope
- LS2 Amazon Textract (Amazon Web Services): the Marketplace could not be read; region unspecified; cannot confirm scope
- LS3 Adobe Acrobat Sign (Adobe): the Marketplace could not be read; region unspecified; cannot confirm scope
- LS4 Okta Workforce Identity (Okta): the Marketplace could not be read; region unspecified; cannot confirm scope
- LS5 Twilio SendGrid (Twilio): the Marketplace could not be read; region unspecified; cannot confirm scope
- LS6 PostgreSQL (self-hosted) (self): the Marketplace could not be read; region unspecified; cannot confirm scope

## Verification log

- machine-checked: 1 (C1)
- needs user confirmation: 11 (C2, C3, C4, C5, U2, LS1, LS2, LS3, LS4, LS5, LS6)
- assumption: 6 (A1, A2, A3, A4, A5, A6)

Detail: `factcheck.md`, `missing-inputs.md` in this folder. `cost-roi.md` and `decision.md` were not written: there is nothing to compute until the inputs are supplied.
