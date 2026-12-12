# Evaluation

Output: `sample_out.csv`; requests: `sample_marketing_requests.csv`; cases evaluated: 8; judge: off.

Each case is checked from the output row, its agent trace and the dataset: Evidence (brief and scopes retrieved, every cited ID exists and was reported by `as_of`), Reasoning (metrics recomputed from the cited reports, creative timestamp and quote checks, completeness of proposed tests with cost and timing) and Decision (campaign ads and eligible scopes only, caps, budget arithmetic, secondary limit).

## Summary

| Verdict | Cases |
| --- | --- |
| PASS | 7 |
| WARN | 1 |
| FAIL | 0 |

| Group | Check | ok | warn | fail |
| --- | --- | --- | --- | --- |
| decision | eligibility_caps_budget | 8 | 0 | 0 |
| decision | follows_objective | 8 | 0 | 0 |
| decision | funded_rows_meet_limit | 8 | 0 | 0 |
| decision | rationale_cites_goal_budget_limit | 7 | 1 | 0 |
| evidence | brief | 8 | 0 | 0 |
| evidence | citations_exist_by_as_of | 8 | 0 | 0 |
| evidence | scopes_retrieved | 8 | 0 | 0 |
| reasoning | comparisons_valid | 8 | 0 | 0 |
| reasoning | creative_claims | 8 | 0 | 0 |
| reasoning | metrics_match_evidence | 8 | 0 | 0 |
| reasoning | metrics_recomputed_from_cited_records | 8 | 0 | 0 |
| reasoning | requested_content_present | 8 | 0 | 0 |
| reasoning | test_cost_reported | 1 | 0 | 0 |

## Sample calibration (agreement with the worked plans, 8 sample case(s) in this output)

| Field | Agree |
| --- | --- |
| allocations (ad, scope, amount) | 8/8 |
| allocations (ad, scope) | 8/8 |
| unallocated | 8/8 |
| decision metrics values | 8/8 |
| comparison statuses | 8/8 |
| creative recommendations present | 5/8 |
| reference evidence IDs cited (recall >= 80%) | 0/8 |

## Cases

- `case_19` **PASS** - all checks passed (steps not ok: none)
- `case_12` **PASS** - all checks passed (steps not ok: none)
- `case_636` **PASS** - all checks passed (steps not ok: none)
- `case_34` **PASS** - all checks passed (steps not ok: none)
- `case_01` **PASS** - all checks passed (steps not ok: none)
- `case_32` **PASS** - all checks passed (steps not ok: none)
- `case_637` **WARN** - rationale_cites_goal_budget_limit: rationale does not mention the budget and the secondary limit (steps not ok: rationale_cites_goal_budget_limit)
- `case_30` **PASS** - all checks passed (steps not ok: none)
