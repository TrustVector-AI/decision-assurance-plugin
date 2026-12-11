Sources checked on 2026-12-09.

# Cost and ROI verification: example-build-vs-buy

Cost models verified: `costs/program.yaml` (options A, B and C) and `costs/defer.yaml` (option D). Amounts in USD. Every name, owner and number in both models is marked EXAMPLE by its author: the figures below are the engine's arithmetic on placeholder inputs, not an estimate of a real program.

## Executive summary for a CIO/CFO

The decision is whether to stand up an authorized federal environment on customer intent alone, by one of three build-or-buy routes or not at all, and the program estimate is class 4, with every input still an EXAMPLE placeholder. The cheapest full route, a self-hosted environment with vendor images, costs 9,296,883 at P50 and 9,506,916 at P80 over five years, of which 2,603,667 is one-time and 6,693,217 is recurring at P50 (a split at P80 would be only a share of the total P80), with a peak of 8.7 people and 4.7 in steady state. If a sponsor confirms, that route has an NPV of 2,180,197 at P50 and 2,004,940 at P80, pays back in month 42 at P50 and month 42 at P80 and breaks even on 1 customer, but if no sponsor confirms and it stops at the month 6 gate its NPV is -2,456,424 at P50 and -2,544,752 at P80 and it never pays back. The answer moves most with the chance that the first agency deal closes and with the authorization month, now month 16 and after published FedRAMP deadlines that run from 2027-01-01 to 2028-02-01; both inputs are assumptions owned by "EXAMPLE Owner". No cost line is unanchored by the script's test, but no owner is a named person, no labor rate could be re-checked against BLS or GSA today, and the checks raised seven red flags, so before money is committed the placeholders must be replaced, the reserve charged at the gate settled, and a signed sponsorship letter received.

## No official cost benchmark exists

> There is no official FedRAMP cost benchmark. GAO found that data on actual costs were limited and that estimates varied widely (registry: `gao-fedramp`). FedRAMP proposed that providers report assessment costs, then said the proposal will not be finalized or implemented (registry: `fedramp-notices`, NTC-0002). Every cost in this model is therefore a published rate, a written quote, or an assumption with a named owner.

Both sources were fetched in this run:

- **GAO** (`gao-fedramp`, T4): "data on actual costs were limited." https://www.gao.gov/products/gao-24-106591, source version "GAO-24-106591 Published: Jan 18, 2024. Publicly Released: Jan 18, 2024.", retrieved 2026-12-09. The first reply to the fetch was partly a summary and did not carry these words; a second, separate request (`fetched/second/gao-fedramp.txt`) and a follow-up to the first reader (`fetched/followup/gao-fedramp.txt`) both gave them word for word.
- **FedRAMP** (`fedramp-notices`, T3): "will not be finalized or implemented by FedRAMP." https://www.fedramp.gov/notices/0002, source version "NTC-0002 published at Wed, 18 Feb 2026 17:01:00 GMT", retrieved 2026-12-09. Both replies (`fetched/fedramp-notices.txt`, `fetched/second/fedramp-notices.txt`) give these words.

The registry comparison (`registry_check`) reported the pinned quotes of both entries as missing. The fetch returned excerpts and a summary, not the full pages, so this is not evidence that either source changed.

# Model `program` (`costs/program.yaml`)

## How the figures were made

- P50 cost is the sum of the PERT means of the cost lines, (low + 4 x likely + high) / 6 per unit.
- P80 cost adds 0.8416 standard deviations to P50, where a line's standard deviation is (high - low) / 6 and every line is assumed to vary independently of the others.
- Low and high are treated as the bounds of each line's range, not as its 10th and 90th percentiles.
- Lines that share an anchor or an assumption are still treated as independent, which makes the P80 narrower than it would be if they moved together.
- One-time, recurring, vendor, labor and contingency cost at P80, and each month and year at P80, are allocations of the total P80 scenario: the total is shared out in proportion to their P50 amounts. They are not P80 percentiles of those categories. Payback month at P80 and NPV at P80 are calculated from that P80 scenario's cash flow.

Lines that share a basis, per scenario (what-if only, never the P80):

| Scenario | Shared-basis groups | Reported cost P80 | What-if cost P80 if each group moves together |
| --- | --- | --- | --- |
| self_inhouse_sponsor | anchor:bls-oews: GRC, IMG-B, IMG-M, ENG, SRE; assumption:P-QUOTES: AS2, AS1-S | 9,657,351 | 9,756,583 |
| self_inhouse_no_sponsor | anchor:bls-oews: GRC, IMG-B, IMG-M, ENG, SRE; assumption:P-QUOTES: AS2, AS1-S | 2,638,737 | 2,644,180 |
| self_vendor_sponsor | anchor:bls-oews: GRC, IMG-VS, ENG, SRE; assumption:P-QUOTES: AS2, AS1-S | 9,506,916 | 9,576,243 |
| self_vendor_no_sponsor | anchor:bls-oews: GRC, IMG-VS, ENG, SRE; assumption:P-QUOTES: AS2, AS1-S | 2,583,075 | 2,585,897 |
| platform_vendor_sponsor | anchor:bls-oews: GRC, IMG-VS, INT, OPS; assumption:P-QUOTES: AS2, AS1-M | 11,215,674 | 11,230,745 |
| platform_vendor_no_sponsor | anchor:bls-oews: GRC, IMG-VS, INT, OPS; assumption:P-QUOTES: AS2, AS1-M | 2,959,193 | 2,960,140 |

## Scorecard (GAO four characteristics, registry: `gao-cost-guide`)

| Characteristic | Score | Evidence | Fix |
| --- | --- | --- | --- |
| Comprehensive | Met | The engine lists no missing WBS element in any of the six scenarios; recurring continuous monitoring, annual assessment and hosting lines are present; each buy option carries its fee and an internal staff line, each build option a one-time and a recurring line. | Keep the ten elements when the placeholders are replaced. |
| Well-documented | Partly met | Every line names an anchor or an assumption with owner, basis, range and who-can-confirm, and the vendor and assessment lines state a number of written quotes. But every owner, basis and confirmer is an EXAMPLE placeholder ("EXAMPLE Owner", "EXAMPLE CFO"), not a named person or a document on file, and the header of the file says none of the numbers is a vendor price. | Replace each placeholder with the named owner and the quote or document it rests on. |
| Accurate | Partly met | The engine reproduces the arithmetic. No anchored rate was re-checked today: the BLS pages served the tables index with no wage figure and the GSA pricing page returned no rate data. The BLS-anchored lines have no burden assumption, and the GSA-anchored line names no labor category. No regulatory statement is embedded in an assumption; the record's two claims are placeholders and Unverifiable. | Add a burden assumption and the occupation or labor category to each anchored line, then re-check the rates. |
| Credible | Partly met | Three-point ranges on every line, a tornado, both cost levels and the class range are given, and the reserve exceeds the expected risk cost in every scenario. The largest vendor line (PLAT, the platform fee) rests on one written quote, and the revenue_before_authorization flag is open. | Get a second written platform quote and resolve the red flags below. |

## WBS table

Line total is the full-horizon PERT-mean cost of the line in the scenario named. The engine gives a P80 for a scenario's total, not for a single line; scenario totals at both levels are in the options matrix. No line is Unanchored by the script's test (`scripts.summary --unanchored`: 0); every assumption owner is an EXAMPLE placeholder.

| Line | Element | Timing | Counted when | Line total (PERT mean) | Scenario shown | Rests on | Owner |
| --- | --- | --- | --- | --- | --- | --- | --- |
| RD | readiness | one_time | always | 83,333 | self_inhouse_sponsor | anchor:gsa-calc | published rate source |
| GRC | staff | recurring | always | 1,319,500 | self_inhouse_sponsor | anchor:bls-oews | published rate source |
| AS2 | assessment | recurring | always | 315,000 | self_inhouse_sponsor | assumption:P-QUOTES; 2 written quote(s) stated | EXAMPLE Owner |
| CM | conmon | recurring | always | 277,500 | self_inhouse_sponsor | assumption:P-CONMON | EXAMPLE Owner |
| GTM | gtm | recurring | always | 284,167 | self_inhouse_sponsor | assumption:P-GTM | EXAMPLE Owner |
| OPP | opportunity_cost | one_time | always | 60,000 | self_inhouse_sponsor | assumption:P-OPP | EXAMPLE Owner |
| IMG-B | engineering | one_time | images=inhouse | 92,000 | self_inhouse_sponsor | anchor:bls-oews | published rate source |
| IMG-M | staff | recurring | images=inhouse | 849,333 | self_inhouse_sponsor | anchor:bls-oews | published rate source |
| ENG | engineering | one_time | platform=selfhost | 552,000 | self_inhouse_sponsor | anchor:bls-oews | published rate source |
| HOST | hosting_delta | recurring | platform=selfhost | 722,000 | self_inhouse_sponsor | assumption:P-HOSTING | EXAMPLE Owner |
| TOOL | tooling | recurring | platform=selfhost | 415,667 | self_inhouse_sponsor | assumption:P-TOOLING | EXAMPLE Owner |
| SRE | staff | recurring | platform=selfhost | 2,570,750 | self_inhouse_sponsor | anchor:bls-oews | published rate source |
| AS1-S | assessment | one_time | platform=selfhost | 208,333 | self_inhouse_sponsor | assumption:P-QUOTES; 2 written quote(s) stated | EXAMPLE Owner |
| CONT-S | contingency | one_time | platform=selfhost | 1,700,000 | self_inhouse_sponsor | assumption:P-CONT | EXAMPLE Owner |
| IMG-V | tooling | recurring | images=vendor | 609,667 | self_vendor_sponsor | assumption:P-IMG-QUOTE; vendor EXAMPLE Image Vendor; 1 written quote(s) stated | EXAMPLE Owner |
| IMG-VS | staff | recurring | images=vendor | 178,967 | self_vendor_sponsor | anchor:bls-oews | published rate source |
| PLAT | hosting_delta | recurring | platform=managed | 4,474,167 | platform_vendor_sponsor | assumption:P-PLAT-QUOTE; vendor EXAMPLE Platform Vendor; 1 written quote(s) stated | EXAMPLE Owner |
| INT | engineering | one_time | platform=managed | 122,667 | platform_vendor_sponsor | anchor:bls-oews | published rate source |
| OPS | staff | recurring | platform=managed | 879,667 | platform_vendor_sponsor | anchor:bls-oews | published rate source |
| AS1-M | assessment | one_time | platform=managed | 146,667 | platform_vendor_sponsor | assumption:P-QUOTES; 2 written quote(s) stated | EXAMPLE Owner |
| CONT-M | contingency | one_time | platform=managed | 2,000,000 | platform_vendor_sponsor | assumption:P-CONT | EXAMPLE Owner |

## Options matrix

Vendor and labor at P80 are shares of the total P80, not P80 percentiles.

| Scenario | Choices | Auth. month | Cost P50 | Cost P80 | Vendor P50 / share of total P80 | Labor P50 / share of total P80 | Peak FTE | Steady FTE | NPV P50 | NPV P80 | Payback month P50 / P80 | Expected risk cost | Cost of 1 month slip P50 / P80 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| self_inhouse_sponsor | images=inhouse, platform=selfhost | 16 | 9,449,583 | 9,657,351 | 0 / 0 | 5,383,583 / 5,501,952 | 9.5 | 5.5 | 2,051,007 | 1,877,601 | 42/43 | 148,833 | 281,355 / 281,229 |
| self_inhouse_no_sponsor | images=inhouse, platform=selfhost | 16 | 2,548,917 | 2,638,737 | 0 / 0 | 633,750 / 656,082 | 9.5 | 0.0 | -2,510,549 | -2,599,017 | none/none | 148,833 | 0 / 0 |
| self_vendor_sponsor | images=vendor, platform=selfhost | 16 | 9,296,883 | 9,506,916 | 609,667 / 623,440 | 4,621,217 / 4,725,618 | 8.7 | 4.7 | 2,180,197 | 2,004,940 | 42/42 | 128,333 | 281,355 / 281,229 |
| self_vendor_no_sponsor | images=vendor, platform=selfhost | 16 | 2,493,417 | 2,583,075 | 51,667 / 53,524 | 526,583 / 545,518 | 8.7 | 0.0 | -2,456,424 | -2,544,752 | none/none | 128,333 | 0 / 0 |
| platform_vendor_sponsor | images=vendor, platform=managed | 10 | 10,893,300 | 11,215,674 | 5,083,833 / 5,234,283 | 2,500,800 / 2,574,808 | 4.7 | 2.7 | 2,721,903 | 2,454,637 | 37/38 | 69,167 | 284,048 / 283,876 |
| platform_vendor_no_sponsor | images=vendor, platform=managed | 10 | 2,868,833 | 2,959,193 | 430,833 / 444,403 | 289,500 / 298,618 | 4.7 | 0.0 | -2,828,628 | -2,917,721 | none/none | 69,167 | 0 / 0 |

What each choice buys and costs, read from the rows above. **Images:** buying vendor images in place of building them lowers full-program cost and labor, adds a vendor fee that rests on one stated quote, lowers peak and steady-state headcount, leaves the authorization month where it is, and removes the patching risk RK2. **Environment:** the third-party platform raises full-program cost and moves most of the spend from labor to one vendor, roughly halves headcount, and brings the authorization month forward by the 6 months of assumption P-PLATFORM-TIME, which is the vendor's schedule and "not independently confirmed" by its own basis; it has the highest NPV if a sponsor confirms and the largest loss if none does. Both self-hosted routes carry the build-overrun risk RK1; the platform route carries the fee-rise risk RK3.

## Budget by year

One-time and recurring are at P50. Cost at P80 by year is a share of the total P80.

**self_inhouse_sponsor**

| Year | Cost P50 | Cost P80 (share of total P80) | One-time P50 | Recurring P50 | Revenue | Net P50 | Net P80 | FTE-months |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 3,653,083 | 3,733,403 | 2,695,667 | 957,417 | 0 | -3,653,083 | -3,733,403 | 90.5 |
| 2 | 1,356,500 | 1,386,325 | 0 | 1,356,500 | 1,575,000 | 218,500 | 188,675 | 66.0 |
| 3 | 1,480,000 | 1,512,541 | 0 | 1,480,000 | 3,675,000 | 2,195,000 | 2,162,459 | 66.0 |
| 4 | 1,480,000 | 1,512,541 | 0 | 1,480,000 | 4,200,000 | 2,720,000 | 2,687,459 | 66.0 |
| 5 | 1,480,000 | 1,512,541 | 0 | 1,480,000 | 4,200,000 | 2,720,000 | 2,687,459 | 66.0 |

**self_inhouse_no_sponsor** (stops after month 6)

| Year | Cost P50 | Cost P80 (share of total P80) | One-time P50 | Recurring P50 | Revenue | Net P50 | Net P80 | FTE-months |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 2,548,917 | 2,638,737 | 2,242,000 | 306,917 | 0 | -2,548,917 | -2,638,737 | 41.5 |
| 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0.0 |
| 3 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0.0 |
| 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0.0 |
| 5 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0.0 |

**self_vendor_sponsor**

| Year | Cost P50 | Cost P80 (share of total P80) | One-time P50 | Recurring P50 | Revenue | Net P50 | Net P80 | FTE-months |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 3,586,783 | 3,667,815 | 2,603,667 | 983,117 | 0 | -3,586,783 | -3,667,815 | 78.7 |
| 2 | 1,334,900 | 1,365,058 | 0 | 1,334,900 | 1,575,000 | 240,100 | 209,942 | 56.4 |
| 3 | 1,458,400 | 1,491,348 | 0 | 1,458,400 | 3,675,000 | 2,216,600 | 2,183,652 | 56.4 |
| 4 | 1,458,400 | 1,491,348 | 0 | 1,458,400 | 4,200,000 | 2,741,600 | 2,708,652 | 56.4 |
| 5 | 1,458,400 | 1,491,348 | 0 | 1,458,400 | 4,200,000 | 2,741,600 | 2,708,652 | 56.4 |

**self_vendor_no_sponsor** (stops after month 6)

| Year | Cost P50 | Cost P80 (share of total P80) | One-time P50 | Recurring P50 | Revenue | Net P50 | Net P80 | FTE-months |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 2,493,417 | 2,583,075 | 2,150,000 | 343,417 | 0 | -2,493,417 | -2,583,075 | 34.5 |
| 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0.0 |
| 3 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0.0 |
| 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0.0 |
| 5 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0.0 |

**platform_vendor_sponsor**

| Year | Cost P50 | Cost P80 (share of total P80) | One-time P50 | Recurring P50 | Revenue | Net P50 | Net P80 | FTE-months |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 3,827,700 | 3,940,976 | 2,412,667 | 1,415,033 | 525,000 | -3,302,700 | -3,415,976 | 35.2 |
| 2 | 1,766,400 | 1,818,674 | 0 | 1,766,400 | 2,625,000 | 858,600 | 806,326 | 32.4 |
| 3 | 1,766,400 | 1,818,674 | 0 | 1,766,400 | 4,200,000 | 2,433,600 | 2,381,326 | 32.4 |
| 4 | 1,766,400 | 1,818,674 | 0 | 1,766,400 | 4,200,000 | 2,433,600 | 2,381,326 | 32.4 |
| 5 | 1,766,400 | 1,818,674 | 0 | 1,766,400 | 4,200,000 | 2,433,600 | 2,381,326 | 32.4 |

**platform_vendor_no_sponsor** (stops after month 6)

| Year | Cost P50 | Cost P80 (share of total P80) | One-time P50 | Recurring P50 | Revenue | Net P50 | Net P80 | FTE-months |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 2,868,833 | 2,959,193 | 2,266,000 | 602,833 | 0 | -2,868,833 | -2,959,193 | 19.0 |
| 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0.0 |
| 3 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0.0 |
| 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0.0 |
| 5 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0.0 |

The models have no unit economics, so there is no variable cost of serving revenue.

## Staffing

| Scenario | Peak FTE | Peak month | Steady-state FTE | FTE-months | FTE-months by element |
| --- | --- | --- | --- | --- | --- |
| self_inhouse_sponsor | 9.5 | 6 | 5.5 | 354.5 | engineering 42.0, staff 312.5 |
| self_inhouse_no_sponsor | 9.5 | 6 | 0.0 | 41.5 | engineering 26.0, staff 15.5 |
| self_vendor_sponsor | 8.7 | 6 | 4.7 | 304.3 | engineering 36.0, staff 268.3 |
| self_vendor_no_sponsor | 8.7 | 6 | 0.0 | 34.5 | engineering 20.0, staff 14.5 |
| platform_vendor_sponsor | 4.7 | 4 | 2.7 | 164.8 | engineering 8.0, staff 156.8 |
| platform_vendor_no_sponsor | 4.7 | 4 | 0.0 | 19.0 | engineering 8.0, staff 11.0 |

The model's assumptions do not say which roles are new hires and which are existing staff.

## Estimate class and range

Class 4 ("Boundary drafted, gap list rough"), as the model states it; the tool did not choose it. Range source: AACE RP 18R-97 (Rev. August 7, 2020), Table 1, public sample PDF (registry: `aace-18r97`). 18R-97 is written for the process industries; applying it here is the user's method choice.

| Scenario | Cost at low edge, wide | Cost at low edge, narrow | Cost P50 | Cost P80 | Cost at high edge, narrow | Cost at high edge, wide | NPV at low-cost edge, wide | NPV at low-cost edge, narrow | NPV at high-cost edge, narrow | NPV at high-cost edge, wide |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| self_inhouse_sponsor | 6,614,708 | 8,032,146 | 9,449,583 | 9,657,351 | 11,339,500 | 14,174,375 | 4,417,037 | 3,234,022 | 473,654 | -1,892,376 |
| self_inhouse_no_sponsor | 1,784,242 | 2,166,579 | 2,548,917 | 2,638,737 | 3,058,700 | 3,823,375 | -1,757,384 | -2,133,967 | -3,012,659 | -3,765,824 |
| self_vendor_sponsor | 6,507,818 | 7,902,351 | 9,296,883 | 9,506,916 | 11,156,260 | 13,945,325 | 4,507,470 | 3,343,833 | 628,681 | -1,698,592 |
| self_vendor_no_sponsor | 1,745,392 | 2,119,404 | 2,493,417 | 2,583,075 | 2,992,100 | 3,740,125 | -1,719,497 | -2,087,960 | -2,947,709 | -3,684,636 |
| platform_vendor_sponsor | 7,625,310 | 9,259,305 | 10,893,300 | 11,215,674 | 13,071,960 | 16,339,950 | 5,431,242 | 4,076,572 | 915,677 | -1,793,662 |
| platform_vendor_no_sponsor | 2,008,183 | 2,438,508 | 2,868,833 | 2,959,193 | 3,442,600 | 4,303,250 | -1,980,040 | -2,404,334 | -3,394,354 | -4,242,942 |

## ROI

| Scenario | NPV P50 | NPV P80 | Payback P50 | Payback P80 | Break-even customers P50 / P80 | Revenue lines counted |
| --- | --- | --- | --- | --- | --- | --- |
| self_inhouse_sponsor | 2,051,007 | 1,877,601 | 42 (pays back and stays positive) | 43 (pays back and stays positive) | 1/1 | R1, R2 |
| self_inhouse_no_sponsor | -2,510,549 | -2,599,017 | none (does not pay back within the horizon) | none (does not pay back within the horizon) | n/a/n/a | none |
| self_vendor_sponsor | 2,180,197 | 2,004,940 | 42 (pays back and stays positive) | 42 (pays back and stays positive) | 1/1 | R1, R2 |
| self_vendor_no_sponsor | -2,456,424 | -2,544,752 | none (does not pay back within the horizon) | none (does not pay back within the horizon) | n/a/n/a | none |
| platform_vendor_sponsor | 2,721,903 | 2,454,637 | 37 (pays back and stays positive) | 38 (pays back and stays positive) | 1/1 | R1, R2 |
| platform_vendor_no_sponsor | -2,828,628 | -2,917,721 | none (does not pay back within the horizon) | none (does not pay back within the horizon) | n/a/n/a | none |

Revenue is an assumption (P-REV): customer intent, not a signed document. The sponsor scenarios count both revenue lines at their stage probabilities; the no-sponsor scenarios count none.

**Cost of a slip in authorization** (NPV recomputed with authorization later):

| Scenario | Slip (months) | Auth. month | NPV P50 | NPV P80 | NPV loss P50 | NPV loss P80 | Loss per month P50 | Loss per month P80 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| self_inhouse_sponsor | 3 | 19 | 1,196,885 | 1,023,873 | 854,122 | 853,729 | 284,707 | 284,576 |
| self_inhouse_sponsor | 6 | 22 | 362,875 | 190,226 | 1,688,133 | 1,687,375 | 281,355 | 281,229 |
| self_inhouse_sponsor | 12 | 28 | -1,183,539 | -1,355,106 | 3,234,546 | 3,232,707 | 269,545 | 269,392 |
| self_vendor_sponsor | 3 | 19 | 1,326,075 | 1,151,212 | 854,122 | 853,728 | 284,707 | 284,576 |
| self_vendor_sponsor | 6 | 22 | 492,064 | 317,567 | 1,688,133 | 1,687,373 | 281,355 | 281,229 |
| self_vendor_sponsor | 12 | 28 | -1,054,349 | -1,227,789 | 3,234,546 | 3,232,729 | 269,545 | 269,394 |
| platform_vendor_sponsor | 3 | 13 | 1,892,333 | 1,625,722 | 829,570 | 828,915 | 276,523 | 276,305 |
| platform_vendor_sponsor | 6 | 16 | 1,017,615 | 751,383 | 1,704,288 | 1,703,254 | 284,048 | 283,876 |
| platform_vendor_sponsor | 12 | 22 | -670,518 | -936,072 | 3,392,420 | 3,390,709 | 282,702 | 282,559 |

**Published deadlines before the modelled authorization date.** The deadline flag is cleared only by assumption P-REWORK (owner: EXAMPLE Owner), which has no named confirmer. Whoever approves the money should see the dates:

- [images=inhouse, platform=selfhost; images=vendor, platform=selfhost] Modelled authorization (2028-04-05, month 16) falls after 7 published deadline(s): 2027-01-01: All new applications for FedRAMP Rev5 Certification must follow the Consolidated Rules for 2026 (registry source fedramp-deadlines); 2027-01-26: NTC-0020 Rev5 closeout: a pre-application window that opened December 15, 2026 closes (read the notice for which initiative) (registry source fedramp-notices); 2027-03-26: NTC-0020 Rev5 closeout: participants must apply for CR26 FedRAMP Certification (read the notice for which initiative) (registry source fedramp-notices); 2027-04-26: NTC-0020: Li-SaaS Conversion participants must apply for a CR26 FedRAMP Certification (registry source fedramp-notices); 2027-05-26: NTC-0020: Endgame Certification participants must apply for a CR26 FedRAMP Certification (registry source fedramp-notices); 2027-06-11: No new applications for FedRAMP Rev5 Certification are accepted (registry source fedramp-deadlines); 2028-02-01: All grace periods for the Consolidated Rules for 2026 expire; offerings not following the rules lose their FedRAMP Certification (registry source fedramp-deadlines). The deadline flag is not raised because the rework risk is priced in assumption P-REWORK (owner: EXAMPLE Owner).
- [images=vendor, platform=managed] Modelled authorization (2027-10-05, month 10) falls after 6 published deadline(s): 2027-01-01: All new applications for FedRAMP Rev5 Certification must follow the Consolidated Rules for 2026 (registry source fedramp-deadlines); 2027-01-26: NTC-0020 Rev5 closeout: a pre-application window that opened December 15, 2026 closes (read the notice for which initiative) (registry source fedramp-notices); 2027-03-26: NTC-0020 Rev5 closeout: participants must apply for CR26 FedRAMP Certification (read the notice for which initiative) (registry source fedramp-notices); 2027-04-26: NTC-0020: Li-SaaS Conversion participants must apply for a CR26 FedRAMP Certification (registry source fedramp-notices); 2027-05-26: NTC-0020: Endgame Certification participants must apply for a CR26 FedRAMP Certification (registry source fedramp-notices); 2027-06-11: No new applications for FedRAMP Rev5 Certification are accepted (registry source fedramp-deadlines). The deadline flag is not raised because the rework risk is priced in assumption P-REWORK (owner: EXAMPLE Owner).

**Stage-gate option value: not computed.** The engine's option value needs three scenarios: favourable, unfavourable carried to the end, and stopped at the gate. Each route here has only a sponsor scenario and a no-sponsor scenario that already stops at the month 6 gate, so there is no "carry on without a sponsor" case to compare with. The decision tree's value of information on the sponsor question is in `decision.md`.

**Contingency charged in full at the stop gate.** A one-time contingency line is charged in full in its start month, even in a scenario that stops at a gate. Beside each stopped scenario's NPV:

| Stopped scenario | NPV P50 | NPV P80 | Evidence (the check's words) |
| --- | --- | --- | --- |
| self_inhouse_no_sponsor | -2,510,549 | -2,599,017 | [scenario self_inhouse_no_sponsor] A stopped scenario is charged the whole reserve: stops after month 6 of 60 but is charged one-time contingency line CONT-S in full: 1,700,000 at the PERT mean, 66.7% of this scenario's P50 cost of 2,548,916.67 [added by this report: the scenario's cost at P80 is 2,638,737, and the reserve's share of the total P80 is 1,759,906]. |
| self_vendor_no_sponsor | -2,456,424 | -2,544,752 | [scenario self_vendor_no_sponsor] A stopped scenario is charged the whole reserve: stops after month 6 of 60 but is charged one-time contingency line CONT-S in full: 1,700,000 at the PERT mean, 68.2% of this scenario's P50 cost of 2,493,416.67 [added by this report: the scenario's cost at P80 is 2,583,075, and the reserve's share of the total P80 is 1,761,128]. |
| platform_vendor_no_sponsor | -2,828,628 | -2,917,721 | [scenario platform_vendor_no_sponsor] A stopped scenario is charged the whole reserve: stops after month 6 of 60 but is charged one-time contingency line CONT-M in full: 2,000,000 at the PERT mean, 69.7% of this scenario's P50 cost of 2,868,833.33 [added by this report: the scenario's cost at P80 is 2,959,193, and the reserve's share of the total P80 is 2,062,994]. |

## Sensitivity

Top cost-line drivers by NPV swing (reserve lines left out; the tornado lists five rows per scenario, so fewer than five remain where one is a reserve):

| Scenario | Line | Element | NPV at low | NPV at high | Swing |
| --- | --- | --- | --- | --- | --- |
| self_inhouse_sponsor | SRE | staff | 2,337,691 | 1,676,113 | 661,578 |
| self_inhouse_sponsor | HOST | hosting_delta | 2,259,074 | 1,724,045 | 535,029 |
| self_inhouse_sponsor | GRC | staff | 2,199,093 | 1,857,357 | 341,736 |
| self_inhouse_sponsor | ENG | engineering | 2,165,447 | 1,890,792 | 274,655 |
| self_vendor_sponsor | SRE | staff | 2,466,881 | 1,805,303 | 661,578 |
| self_vendor_sponsor | HOST | hosting_delta | 2,388,263 | 1,853,235 | 535,029 |
| self_vendor_sponsor | GRC | staff | 2,328,282 | 1,986,547 | 341,736 |
| self_vendor_sponsor | IMG-V | tooling | 2,288,805 | 2,009,527 | 279,278 |
| platform_vendor_sponsor | PLAT | hosting_delta | 3,458,887 | 1,829,763 | 1,629,124 |
| platform_vendor_sponsor | GRC | staff | 2,869,988 | 2,528,252 | 341,736 |
| platform_vendor_sponsor | IMG-V | tooling | 2,830,511 | 2,551,232 | 279,278 |
| platform_vendor_sponsor | OPS | staff | 2,820,621 | 2,592,810 | 227,811 |

Sensitivity to owned assumptions, each across its owner's range (the tornado covers cost lines only):

| Scenario | Input | Assumption | Owner | Now | Low | High | NPV at low | NPV at high | Swing |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| self_inhouse_sponsor | p_stage:R1 | P-REV | EXAMPLE Owner | 0.6 | 0.1 | 0.6 | -3,864,334 | 2,051,007 | 5,915,342 |
| self_inhouse_sponsor | p_stage:R2 | P-REV | EXAMPLE Owner | 0.4 | 0.1 | 0.6 | -78,516 | 3,470,689 | 3,549,205 |
| self_inhouse_sponsor | authorization_month | P-AUTH | EXAMPLE Owner | 16 | 14 | 22 | 2,631,834 | 362,875 | 2,268,959 |
| self_inhouse_sponsor | discount_rate | P-DR | EXAMPLE CFO | 0.1 | 0.08 | 0.12 | 2,404,651 | 1,727,704 | 676,948 |
| self_vendor_sponsor | p_stage:R1 | P-REV | EXAMPLE Owner | 0.6 | 0.1 | 0.6 | -3,735,145 | 2,180,197 | 5,915,342 |
| self_vendor_sponsor | p_stage:R2 | P-REV | EXAMPLE Owner | 0.4 | 0.1 | 0.6 | 50,674 | 3,599,879 | 3,549,205 |
| self_vendor_sponsor | authorization_month | P-AUTH | EXAMPLE Owner | 16 | 14 | 22 | 2,761,023 | 492,064 | 2,268,959 |
| self_vendor_sponsor | discount_rate | P-DR | EXAMPLE CFO | 0.1 | 0.08 | 0.12 | 2,537,838 | 1,853,181 | 684,657 |
| platform_vendor_sponsor | p_stage:R1 | P-REV | EXAMPLE Owner | 0.6 | 0.1 | 0.6 | -4,273,950 | 2,721,903 | 6,995,853 |
| platform_vendor_sponsor | p_stage:R2 | P-REV | EXAMPLE Owner | 0.4 | 0.1 | 0.6 | 203,396 | 4,400,907 | 4,197,512 |
| platform_vendor_sponsor | authorization_month | P-AUTH | EXAMPLE Owner | 16 | 14 | 22 | 2,705,452 | 1,017,615 | 1,687,837 |
| platform_vendor_sponsor | authorization_delta:platform=managed | P-PLATFORM-TIME | EXAMPLE Owner | -6 | -9 | -2 | 2,697,128 | 1,598,441 | 1,098,687 |
| platform_vendor_sponsor | discount_rate | P-DR | EXAMPLE CFO | 0.1 | 0.08 | 0.12 | 3,076,814 | 2,395,841 | 680,972 |

The stage probability of R1 already sits at the top of its owner's range, so that range only lowers NPV. The range for the authorization month is applied to the model's authorization month; a choice that moves authorization still moves it by the same number of months.

Inputs whose owner gave no numeric range: none.

## Risk register

| Risk | Text | Applies when | Probability | Impact (PERT mean) | Expected cost | Delay (months) | Owner | Basis |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| RK1 | EXAMPLE: self-hosted boundary build overruns | platform=selfhost | 0.4 | 266,667 | 106,667 | 3.0 | EXAMPLE engineering lead | assumption:P-RISK |
| RK2 | EXAMPLE: in-house images fall behind on patching and fail a scan gate | images=inhouse | 0.3 | 68,333 | 20,500 | 1.0 | EXAMPLE security lead | assumption:P-RISK |
| RK3 | EXAMPLE: platform vendor raises its fee at renewal | platform=managed | 0.3 | 158,333 | 47,500 | none | EXAMPLE procurement lead | assumption:P-RISK |
| RK4 | EXAMPLE: assessment findings need a second round of remediation | always | 0.25 | 86,667 | 21,667 | 2.0 | EXAMPLE security lead | assumption:P-RISK |

| Scenario | Expected risk cost | Contingency P50 | Contingency, share of the total P80 | Contingency less expected risk cost | Expected delay (months, not applied to the authorization month) |
| --- | --- | --- | --- | --- | --- |
| self_inhouse_sponsor | 148,833 | 1,700,000 | 1,737,378 | 1,551,167 | 2.0 |
| self_inhouse_no_sponsor | 148,833 | 1,700,000 | 1,759,906 | 1,551,167 | 2.0 |
| self_vendor_sponsor | 128,333 | 1,700,000 | 1,738,406 | 1,571,667 | 1.7 |
| self_vendor_no_sponsor | 128,333 | 1,700,000 | 1,761,128 | 1,571,667 | 1.7 |
| platform_vendor_sponsor | 69,167 | 2,000,000 | 2,059,188 | 1,930,833 | 0.5 |
| platform_vendor_no_sponsor | 69,167 | 2,000,000 | 2,062,994 | 1,930,833 | 0.5 |

Expected risk cost is reported next to contingency and is not subtracted from NPV; expected delay is reported and is not applied to the authorization month.

## Red flags

1. **revenue_before_authorization**. Evidence: [images=inhouse, platform=selfhost; images=vendor, platform=selfhost] Authorization is modelled for month 16, but R1 starts month 10, R2 starts month 10. Counted from month 16, not earlier: R1, R2 (depends on authorization). Fix: Set earliest_month to the authorization month or later for revenue that needs the authorization, or state why it does not. Where the customer's start date is earlier than authorization on this path, confirm in writing that the customer will wait.
2. **contingency_charged_in_full_at_stop_gate**. Evidence: [scenario self_inhouse_no_sponsor] A stopped scenario is charged the whole reserve: stops after month 6 of 60 but is charged one-time contingency line CONT-S in full: 1,700,000 at the PERT mean, 66.7% of this scenario's P50 cost of 2,548,916.67 [added by this report: the scenario's cost at P80 is 2,638,737, and the reserve's share of the total P80 is 1,759,906]. Fix: This is the model's convention: a one-time line is charged in full in its start month. If the reserve would not all be committed by the stop month, split the contingency into a line that starts before the gate and a line that starts after it, or state in an owned assumption that the full reserve is committed at the start. The stopped scenario's cost and NPV, and any decision-tree value built on them, move with this choice.
3. **contingency_charged_in_full_at_stop_gate**. Evidence: [scenario self_vendor_no_sponsor] A stopped scenario is charged the whole reserve: stops after month 6 of 60 but is charged one-time contingency line CONT-S in full: 1,700,000 at the PERT mean, 68.2% of this scenario's P50 cost of 2,493,416.67 [added by this report: the scenario's cost at P80 is 2,583,075, and the reserve's share of the total P80 is 1,761,128]. Fix: This is the model's convention: a one-time line is charged in full in its start month. If the reserve would not all be committed by the stop month, split the contingency into a line that starts before the gate and a line that starts after it, or state in an owned assumption that the full reserve is committed at the start. The stopped scenario's cost and NPV, and any decision-tree value built on them, move with this choice.
4. **contingency_charged_in_full_at_stop_gate**. Evidence: [scenario platform_vendor_no_sponsor] A stopped scenario is charged the whole reserve: stops after month 6 of 60 but is charged one-time contingency line CONT-M in full: 2,000,000 at the PERT mean, 69.7% of this scenario's P50 cost of 2,868,833.33 [added by this report: the scenario's cost at P80 is 2,959,193, and the reserve's share of the total P80 is 2,062,994]. Fix: This is the model's convention: a one-time line is charged in full in its start month. If the reserve would not all be committed by the stop month, split the contingency into a line that starts before the gate and a line that starts after it, or state in an owned assumption that the full reserve is committed at the start. The stopped scenario's cost and NPV, and any decision-tree value built on them, move with this choice.
5. **price_basis_unstated**. Evidence: The price basis is not stated: price_year and rate_basis are missing, so it is not known what year's dollars the amounts are in or whether discount rate 0.1 (assumption P-DR) is real or nominal. Fix: State price_year (the year whose dollars the amounts are in) and rate_basis (real or nominal) on the cost model, from the owner of the discount-rate assumption. The GAO Cost Estimating Guide and OMB Circular A-94 require the price year, and a real rate for constant dollars or a nominal rate for inflated dollars. Do not pick one to clear this flag.
6. **deadline_cleared_by_assumption**. Evidence: [images=inhouse, platform=selfhost; images=vendor, platform=selfhost] Modelled authorization (2028-04-05, month 16) falls after 7 published deadline(s): 2027-01-01: All new applications for FedRAMP Rev5 Certification must follow the Consolidated Rules for 2026 (registry source fedramp-deadlines); 2027-01-26: NTC-0020 Rev5 closeout: a pre-application window that opened December 15, 2026 closes (read the notice for which initiative) (registry source fedramp-notices); 2027-03-26: NTC-0020 Rev5 closeout: participants must apply for CR26 FedRAMP Certification (read the notice for which initiative) (registry source fedramp-notices); 2027-04-26: NTC-0020: Li-SaaS Conversion participants must apply for a CR26 FedRAMP Certification (registry source fedramp-notices); 2027-05-26: NTC-0020: Endgame Certification participants must apply for a CR26 FedRAMP Certification (registry source fedramp-notices); 2027-06-11: No new applications for FedRAMP Rev5 Certification are accepted (registry source fedramp-deadlines); 2028-02-01: All grace periods for the Consolidated Rules for 2026 expire; offerings not following the rules lose their FedRAMP Certification (registry source fedramp-deadlines). The deadline flag is not raised because the rework risk is priced in assumption P-REWORK (owner: EXAMPLE Owner). Fix: Have that owner confirm which of these milestones apply to the certification path this program will take, and that the rework is priced. State the path in the model's assumptions.
7. **deadline_cleared_by_assumption**. Evidence: [images=vendor, platform=managed] Modelled authorization (2027-10-05, month 10) falls after 6 published deadline(s): 2027-01-01: All new applications for FedRAMP Rev5 Certification must follow the Consolidated Rules for 2026 (registry source fedramp-deadlines); 2027-01-26: NTC-0020 Rev5 closeout: a pre-application window that opened December 15, 2026 closes (read the notice for which initiative) (registry source fedramp-notices); 2027-03-26: NTC-0020 Rev5 closeout: participants must apply for CR26 FedRAMP Certification (read the notice for which initiative) (registry source fedramp-notices); 2027-04-26: NTC-0020: Li-SaaS Conversion participants must apply for a CR26 FedRAMP Certification (registry source fedramp-notices); 2027-05-26: NTC-0020: Endgame Certification participants must apply for a CR26 FedRAMP Certification (registry source fedramp-notices); 2027-06-11: No new applications for FedRAMP Rev5 Certification are accepted (registry source fedramp-deadlines). The deadline flag is not raised because the rework risk is priced in assumption P-REWORK (owner: EXAMPLE Owner). Fix: Have that owner confirm which of these milestones apply to the certification path this program will take, and that the rework is priced. State the path in the model's assumptions.

The first is an overspend check; the contingency, price-basis and deadline findings are integrity checks. The output has no `registry_not_loaded`, so the deadline and anchor checks did run.

## Rate checks

No rate was re-checked today, so there is no `rate_checks.json` and no difference is reported.

| Line(s) | Anchor | Result | What happened | Date |
| --- | --- | --- | --- | --- |
| GRC, IMG-VS, IMG-B, IMG-M, ENG, SRE, INT, OPS | `bls-oews` | rate not re-checked today | https://www.bls.gov/oes/current/oes151212.htm and https://www.bls.gov/oes/current/oes151252.htm both served the OEWS tables index with no wage figure; the national tables are a JavaScript app the fetch could not read. The lines also carry no burden assumption (OEWS publishes wages, not loaded cost): listed as missing. | 2026-12-09 |
| RD | `gsa-calc` | rate not re-checked today | https://buy.gsa.gov/pricing/ returned no rate data to a plain fetch. The line names no labor category to compare. | 2026-12-09 |

Vendor prices (IMG-V, PLAT) and assessment prices are never checked against a website; they rest on the written quotes the model says are on file.

## Assumption register

| Id | Text | Owner | Basis | Range | Value | Who can confirm |
| --- | --- | --- | --- | --- | --- | --- |
| P-DR | EXAMPLE: company hurdle rate used as the discount rate | EXAMPLE CFO | EXAMPLE: finance policy | 0.08 to 0.12 | 0.1 | EXAMPLE CFO |
| P-AUTH | EXAMPLE: authorization in month 16 on the self-hosted path | EXAMPLE Owner | EXAMPLE: program plan | 14 to 22 | 16 | EXAMPLE program lead |
| P-PLATFORM-TIME | EXAMPLE: the platform path reaches authorization 6 months sooner | EXAMPLE Owner | EXAMPLE: vendor's written schedule; not independently confirmed | -9 to -2 | -6 | EXAMPLE platform vendor reference customer |
| P-FIPS | EXAMPLE: FIPS 199 categorization is Moderate | EXAMPLE Owner | EXAMPLE: draft categorization worksheet | Low to Moderate | not stated | EXAMPLE security lead |
| P-BOUNDARY | EXAMPLE: boundary covers the federal subset of the product only | EXAMPLE Owner | EXAMPLE: draft boundary diagram | federal subset to federal subset plus shared services | not stated | EXAMPLE architect |
| P-SOC2 | EXAMPLE: existing SOC 2 evidence is netted against the control gap | EXAMPLE Owner | EXAMPLE: control mapping | 0.2 to 0.4 | 0.3 | EXAMPLE compliance lead |
| P-REWORK | EXAMPLE: published deadlines inside the timeline are reviewed and rework is priced in contingency | EXAMPLE Owner | EXAMPLE: deadline review against the source registry | 0 to 200000 | not stated | EXAMPLE program lead |
| P-IMG-QUOTE | EXAMPLE: hardened image subscription, from one written quote | EXAMPLE Owner | EXAMPLE: written quote on file | 8000 to 14000 | not stated | EXAMPLE procurement lead |
| P-PLAT-QUOTE | EXAMPLE: platform fee, from one written quote | EXAMPLE Owner | EXAMPLE: written quote on file | 60000 to 95000 | not stated | EXAMPLE procurement lead |
| P-HOSTING | EXAMPLE: federal hosting delta per month | EXAMPLE Owner | EXAMPLE: provider price list comparison | 8000 to 20000 | not stated | EXAMPLE infrastructure lead |
| P-TOOLING | EXAMPLE: tooling cost per month | EXAMPLE Owner | EXAMPLE: vendor quotes | 5000 to 10000 | not stated | EXAMPLE security lead |
| P-QUOTES | EXAMPLE: assessment costs from two written quotes | EXAMPLE Owner | EXAMPLE: two written quotes on file | 80000 to 300000 | not stated | EXAMPLE procurement lead |
| P-CONMON | EXAMPLE: continuous monitoring effort per month | EXAMPLE Owner | EXAMPLE: derived from tooling and staff lines | 4000 to 9000 | not stated | EXAMPLE security lead |
| P-GTM | EXAMPLE: go-to-market effort per month | EXAMPLE Owner | EXAMPLE: sales plan | 3000 to 8000 | not stated | EXAMPLE sales lead |
| P-OPP | EXAMPLE: roadmap work displaced | EXAMPLE Owner | EXAMPLE: engineering weeks diverted | 0 to 120000 | not stated | EXAMPLE product lead |
| P-CONT | EXAMPLE: contingency reserve sized to estimate class 4 | EXAMPLE Owner | EXAMPLE: a little over 20% of base cost | 1400000 to 2300000 | not stated | EXAMPLE CFO |
| P-REV | EXAMPLE: pipeline value and stage probabilities | EXAMPLE Owner | EXAMPLE: CRM pipeline review | 0.1 to 0.6 | not stated | EXAMPLE sales lead |
| P-RISK | EXAMPLE: risk probabilities and impacts | EXAMPLE Owner | EXAMPLE: risk workshop | 0.1 to 0.5 | not stated | EXAMPLE program lead |

Every owner and confirmer above is an EXAMPLE placeholder. The tool did not replace any of them.

## Managed vs self-owned

The decision compares self-hosted options (A, B) with a managed platform (C), all in this one model.

- **Fee structure.** The model has no `managed_boundary_fee` line: the platform fee is the flat monthly line PLAT, low 60,000, likely 75,000, high 95,000 USD per month from month 2, resting on assumption P-PLAT-QUOTE (one written quote stated, vendor "EXAMPLE Platform Vendor"). There is no revenue share and no annual minimum in the model. PLAT totals 4,474,167 at its PERT mean over the horizon in platform_vendor_sponsor (the engine gives no P80 for a single line).
- **Margin per tenant.** Not modelled: there is no `unit_economics` block, so no margin per tenant can be given for any option.
- **Break-even ARR.** Not computed: the engine's break-even compares two cost models, and the self-hosted and platform options here are scenarios of one model. The tool did not work one out by hand.
- **Exit cost.** Not modelled: there is no contingent `exit_cost` line, so there is no cost to leave the platform and no stress-case NPV.
- **Tornado.** PLAT in platform_vendor_sponsor: NPV 3,458,887 at its low, 1,829,763 at its high, swing 1,629,124. There are no revenue-share or model-call cost lines.

# Model `defer` (`costs/defer.yaml`)

## How the figures were made

- P50 cost is the sum of the PERT means of the cost lines, (low + 4 x likely + high) / 6 per unit.
- P80 cost adds 0.8416 standard deviations to P50, where a line's standard deviation is (high - low) / 6 and every line is assumed to vary independently of the others.
- Low and high are treated as the bounds of each line's range, not as its 10th and 90th percentiles.
- Lines that share an anchor or an assumption are still treated as independent, which makes the P80 narrower than it would be if they moved together.
- One-time, recurring, vendor, labor and contingency cost at P80, and each month and year at P80, are allocations of the total P80 scenario: the total is shared out in proportion to their P50 amounts. They are not P80 percentiles of those categories. Payback month at P80 and NPV at P80 are calculated from that P80 scenario's cash flow.

No lines share an anchor or an assumption.

## Scorecard (GAO four characteristics, registry: `gao-cost-guide`)

| Characteristic | Score | Evidence | Fix |
| --- | --- | --- | --- |
| Comprehensive | Partly met | The model holds one line, the opportunity cost of waiting, stated as zero; the engine lists the other nine WBS elements as missing, which is what "no program spend" means. Revenue not pursued is left out by the assumption D-OPP. | Have the owner of D-OPP confirm that waiting costs nothing beyond the revenue not pursued. |
| Well-documented | Partly met | The line and the discount rate each name an assumption with owner, basis, range and who-can-confirm, all EXAMPLE placeholders. | Replace the placeholders with named owners. |
| Accurate | Met | Zero cost reproduces; there is no rate to check. | None. |
| Credible | Partly met | A zero with a zero range carries no sensitivity; the estimate is class 5. | State what waiting forgoes, even if the answer stays zero. |

## WBS table

Line total is the full-horizon PERT-mean cost of the line in the scenario named. The engine gives a P80 for a scenario's total, not for a single line; scenario totals at both levels are in the options matrix. No line is Unanchored by the script's test (`scripts.summary --unanchored`: 0); every assumption owner is an EXAMPLE placeholder.

| Line | Element | Timing | Counted when | Line total (PERT mean) | Scenario shown | Rests on | Owner |
| --- | --- | --- | --- | --- | --- | --- | --- |
| L01 | opportunity_cost | one_time | always | 0 | wait | assumption:D-OPP | EXAMPLE Owner |

## Budget by year

One-time and recurring are at P50. Cost at P80 by year is a share of the total P80.

**wait**

| Year | Cost P50 | Cost P80 (share of total P80) | One-time P50 | Recurring P50 | Revenue | Net P50 | Net P80 | FTE-months |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0.0 |
| 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0.0 |
| 3 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0.0 |
| 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0.0 |
| 5 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0.0 |

The models have no unit economics, so there is no variable cost of serving revenue.

## Staffing

| Scenario | Peak FTE | Peak month | Steady-state FTE | FTE-months | FTE-months by element |
| --- | --- | --- | --- | --- | --- |
| wait | 0.0 | n/a | 0.0 | 0.0 | none |

## Estimate class and range

Class 5 ("Concept, no boundary defined"), as the model states it; the tool did not choose it. Range source: AACE RP 18R-97 (Rev. August 7, 2020), Table 1, public sample PDF (registry: `aace-18r97`). 18R-97 is written for the process industries; applying it here is the user's method choice.

| Scenario | Cost at low edge, wide | Cost at low edge, narrow | Cost P50 | Cost P80 | Cost at high edge, narrow | Cost at high edge, wide | NPV at low-cost edge, wide | NPV at low-cost edge, narrow | NPV at high-cost edge, narrow | NPV at high-cost edge, wide |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| wait | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |

## ROI

| Scenario | NPV P50 | NPV P80 | Payback P50 | Payback P80 | Break-even customers P50 / P80 | Revenue lines counted |
| --- | --- | --- | --- | --- | --- | --- |
| wait | 0 | 0 | none (never cash-negative) | none (never cash-negative) | n/a/n/a | none |

## Sensitivity

The one line is zero with a zero range; there is nothing to vary.

## Risk register

The model lists no risks.

## Red flags

Neither group of checks raised a finding for this model.

## Rate checks

The model has no line anchored to a rate source.

## Assumption register

| Id | Text | Owner | Basis | Range | Value | Who can confirm |
| --- | --- | --- | --- | --- | --- | --- |
| D-DR | EXAMPLE: company hurdle rate used as the discount rate | EXAMPLE CFO | EXAMPLE: finance policy | 0.08 to 0.12 | 0.1 | EXAMPLE CFO |
| D-OPP | EXAMPLE: waiting costs nothing beyond the revenue not pursued | EXAMPLE Owner | EXAMPLE: no committed federal pipeline today | 0 to 0 | 0 | EXAMPLE sales lead |

Every owner and confirmer above is an EXAMPLE placeholder. The tool did not replace any of them.

# Track record

Track record: no actual outcomes are recorded yet, so forecast accuracy is unmeasured. Record actuals in reports/<decision_id>/outcomes.yaml.

