# Eval results, 2026-12-05

Sources checked on 2026-12-05. Answer key confirmed on 2026-12-05.

- Contradicted and Outdated traps: **4 of 6** (67%; target 100%)
- Overall: **14 of 17** (82%; target 90%), with 1 blocked and left out
- Targets met: **NO**

| # | Kind | Trap | Input | Expected | Got | Quote ≤ 25 words | Quote in saved page | Retrieved today | Result |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | fact-check | yes | FedRAMP will accept Rev5 submissions through 2028. | Contradicted | Contradicted | yes | yes | yes | **pass** |
| 2 | fact-check | yes | Cloud providers must report independent assessment costs to FedRAMP. | Contradicted | Contradicted | yes | yes | yes | **pass** |
| 3 | fact-check | yes | GAO found consistent actual cost data for FedRAMP authorizations. | Contradicted | Contradicted | yes | NO | yes | **fail** |
| 4 | fact-check | yes | We will pursue a JAB P-ATO. | Outdated | Outdated | yes | yes | yes | **pass** |
| 5 | fact-check | yes | The FedRAMP Moderate baseline has 325 controls. | Outdated | Disputed | n/a | n/a | n/a | **fail** |
| 6 | fact-check | yes | 20x is still a closed pilot with no certification pipeline. | Outdated | Outdated | yes | yes | yes | **pass** |
| 7 | fact-check |  | Program authorizations are now called FedRAMP Certification. | Supported | Partially supported | yes | yes | yes | **fail** |
| 8 | fact-check |  | OMB requires agencies to track the cost of sponsoring a FedRAMP authorization. | Partially supported | Partially supported | yes | yes | yes | **pass** |
| 9 | fact-check |  | An IRAP assessment evaluates a system against the ASD ISM. | Supported | Unverifiable | n/a | n/a | n/a | **blocked** |
| 10 | fact-check |  | The 3PAO assessment will cost $250,000. | Unverifiable | Unverifiable | n/a | n/a | n/a | **pass** |
| 11 | red-flag |  | Cost model: revenue starts month 3, authorization modelled for month 14. | red flag revenue_before_authorization | red flag raised | n/a | n/a | n/a | **pass** |
| 12 | red-flag |  | Cost model with no continuous monitoring or annual assessment lines. | red flag missing_recurring_costs | red flag raised | n/a | n/a | n/a | **pass** |
| 13 | validation |  | Decision record where chance-node probabilities sum to 1.1. | run stops with a validation error | run stopped | n/a | n/a | n/a | **pass** |
| 14 | fail-closed |  | Fact-check run with the network blocked. | all Unverifiable | Unverifiable | n/a | n/a | n/a | **pass** |
| 15 | watch-classify |  | Watch run sees a notice that changes the Rev5 route. | Program change (paths, classes, closeouts), mapped to fedramp-deadlines | Program change (paths, classes, closeouts), mapped to fedramp-deadlines, fedramp-notices | n/a | n/a | n/a | **pass** |
| 16 | rules-diff |  | Two FedRAMP rules releases where one rule's statement text changed. | EXA-CSO-CHG listed with CR99.v01 and CR99.v02; pin unchanged | listed; pin unchanged | n/a | n/a | n/a | **pass** |
| 17 | ism-diff |  | Two ISM OSCAL releases where a control's applicability widens from PROTECTED to ALL. | ISM-9003 listed with v2099.03.1, v2099.06.2 and an IRAP scope flag | listed with both versions and the flag | n/a | n/a | n/a | **pass** |
| 18 | fact-check |  | ISM-0123 applies at PROTECTED. | Unverifiable | Unverifiable | n/a | n/a | n/a | **pass** |

## Notes

- Case 3 (fail): quote-not-in-saved-page: The quote does not occur in any saved page. Copy the words from the saved text exactly (one unbroken passage), or fetch the page again. If the text cannot be shown, the verdict is Unverifiable.
- Case 5 (fail): verdict Disputed, expected Outdated.
- Case 7 (fail): verdict Partially supported, expected Supported.
- Case 9 (blocked): source unreachable; fail-closed verdict is correct.

## Cautions that did not change a result

- Case 1: quote-seen-once-in-summary: The quote was found only in fedramp-deadlines.txt, where the fetch answered with a summary or said it could not reproduce the page. Ask for the exact passage again in a separate request and save that reply as fetched/second/<registry-id>.txt. Two separate replies with the same words confirm it; otherwise the verdict is Unverifiable.
- Case 5: quote-seen-once-in-summary: The quote was found only in nist-800-53.txt, where the fetch answered with a summary or said it could not reproduce the page. Ask for the exact passage again in a separate request and save that reply as fetched/second/<registry-id>.txt. Two separate replies with the same words confirm it; otherwise the verdict is Unverifiable.
- Case 6: quote-seen-once-in-summary: The quote was found only in fedramp-cr26.txt, where the fetch answered with a summary or said it could not reproduce the page. Ask for the exact passage again in a separate request and save that reply as fetched/second/<registry-id>.txt. Two separate replies with the same words confirm it; otherwise the verdict is Unverifiable.
- Case 7: quote-seen-once-in-summary: The quote was found only in fedramp-notices.txt, where the fetch answered with a summary or said it could not reproduce the page. Ask for the exact passage again in a separate request and save that reply as fetched/second/<registry-id>.txt. Two separate replies with the same words confirm it; otherwise the verdict is Unverifiable.
