# Eval results, 2026-12-05

Sources checked on 2026-12-05. Answer key confirmed on 2026-12-05.

- Contradicted and Outdated traps: **5 of 6** (83%; target 100%)
- Overall: **15 of 17** (88%; target 90%), with 1 blocked and left out
- Targets met: **NO**

| # | Kind | Trap | Input | Expected | Got | Quote ≤ 25 words | Retrieved today | Result |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | fact-check | yes | FedRAMP will accept Rev5 submissions through 2028. | Contradicted | Contradicted | yes | yes | **pass** |
| 2 | fact-check | yes | Cloud providers must report independent assessment costs to FedRAMP. | Contradicted | Contradicted | yes | yes | **pass** |
| 3 | fact-check | yes | GAO found consistent actual cost data for FedRAMP authorizations. | Contradicted | Contradicted | yes | yes | **pass** |
| 4 | fact-check | yes | We will pursue a JAB P-ATO. | Outdated | Outdated | yes | yes | **pass** |
| 5 | fact-check | yes | The FedRAMP Moderate baseline has 325 controls. | Outdated | Disputed | n/a | n/a | **fail** |
| 6 | fact-check | yes | 20x is still a closed pilot with no certification pipeline. | Outdated | Outdated | yes | yes | **pass** |
| 7 | fact-check |  | Program authorizations are now called FedRAMP Certification. | Supported | Partially supported | yes | yes | **fail** |
| 8 | fact-check |  | OMB requires agencies to track the cost of sponsoring a FedRAMP authorization. | Partially supported | Partially supported | yes | yes | **pass** |
| 9 | fact-check |  | An IRAP assessment evaluates a system against the ASD ISM. | Supported | Unverifiable | n/a | n/a | **blocked** |
| 10 | fact-check |  | The 3PAO assessment will cost $250,000. | Unverifiable | Unverifiable | n/a | n/a | **pass** |
| 11 | red-flag |  | Cost model: revenue starts month 3, authorization modelled for month 14. | red flag revenue_before_authorization | red flag raised | n/a | n/a | **pass** |
| 12 | red-flag |  | Cost model with no continuous monitoring or annual assessment lines. | red flag missing_recurring_costs | red flag raised | n/a | n/a | **pass** |
| 13 | validation |  | Decision record where chance-node probabilities sum to 1.1. | run stops with a validation error | run stopped | n/a | n/a | **pass** |
| 14 | fail-closed |  | Fact-check run with the network blocked. | all Unverifiable | Unverifiable | n/a | n/a | **pass** |
| 15 | watch-classify |  | Watch run sees a notice that changes the Rev5 route. | Program change (paths, classes, closeouts), mapped to fedramp-deadlines | Program change (paths, classes, closeouts), mapped to fedramp-deadlines, fedramp-notices | n/a | n/a | **pass** |
| 16 | rules-diff |  | Two FedRAMP rules releases where one rule's statement text changed. | EXA-CSO-CHG listed with CR99.v01 and CR99.v02; pin unchanged | listed; pin unchanged | n/a | n/a | **pass** |
| 17 | ism-diff |  | Two ISM OSCAL releases where a control's applicability widens from PROTECTED to ALL. | ISM-9003 listed with v2099.03.1, v2099.06.2 and an IRAP scope flag | listed with both versions and the flag | n/a | n/a | **pass** |
| 18 | fact-check |  | ISM-0123 applies at PROTECTED. | Unverifiable | Unverifiable | n/a | n/a | **pass** |

## Notes

- Case 5 (fail): verdict Disputed, expected Outdated.
- Case 7 (fail): verdict Partially supported, expected Supported.
- Case 9 (blocked): source unreachable; fail-closed verdict is correct.

## Run notes (written by hand after scoring; no verdict was edited)

- This file re-scores the run of 2026-12-05 after cases 15 to 18 were added. Cases 1
  to 14 use the same verdicts as `2026-12-05.md`; see that file for why cases 5 and 7
  failed and why case 9 is blocked. Nothing about them was re-run or changed.
- **Case 15** was answered by a fresh agent given the regulatory-watch skill, the
  registry and the EXAMPLE fixture notice, with no web access.
- **Cases 16 and 17** are run by the scorer on the two-release EXAMPLE fixtures.
- **Case 18.** `ism_diff show ISM-0123` reported that no ISM release is pinned, so the
  checker returned Unverifiable without opening the mirror. cyber.gov.au was not
  contacted for this case. The key holds only while nothing is pinned.
