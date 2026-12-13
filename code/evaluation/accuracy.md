# Sample accuracy (phase 9)

All 37 sample requests were run fresh on the final code, with no cached model answers (`main.py --fresh`, run id
`acc-37`, $0.54). The output was compared field by field with `dataset/sample_output.csv`. The scorer is
`scripts/accuracy.py`, which is repository tooling and is not shipped in `code.zip`; its docstring defines every
field. The baseline is the sample run from phase 5b part 1, made before the phase 8 and 8b fixes. The question type
of each case is the one the agent's parser assigned.

## Headline

| Field | Phase 5b sample run | Final code (`acc-37`) |
| --- | --- | --- |
| Allocation exact (ad, scope, amount) | 36/37 (97.3%) | **37/37 (100%)** |
| Allocation within 1% | 36/37 (97.3%) | **37/37 (100%)** |
| Unallocated amount | 37/37 (100%) | 37/37 (100%) |
| Metric values (primary and secondary, every reference row) | 37/37 (100%) | 37/37 (100%) |
| Secondary status and limit check | 37/37 (100%) | 37/37 (100%) |
| Comparison statuses (analyzed / proposed) match | 14/37 (37.8%) | 17/37 (45.9%) |
| Creative recommendation present when the reference has one | 37/37 (100%) | 36/37 (97.3%) |
| Priced test fields (cost, available, fits budget) | 2/2 (100%) | 2/2 (100%) |
| Citations valid (exist for the case, in scope, dated by `as_of`) | 35/37 (94.6%) | **37/37 (100%)** |
| **Overall (all scored fields)** | 271/298 (90.9%) | **277/298 (93.0%)** |

The decision fields match the reference in 37 of 37 cases: allocation, unallocated amount, metrics and secondary
limit checks. Almost every remaining difference is a test the agent proposes where the reference proposes none.

## By question type

| Question type | Cases | Phase 5b sample run | Final code |
| --- | --- | --- | --- |
| allocation | 22 | 89.8% | 91.5% |
| test_followup | 6 | 96.0% | 100% |
| capacity_check | 4 | 90.6% | 90.6% |
| net_value | 2 | 93.8% | 100% |
| claim_check | 1 | 87.5% | 75.0% |
| other | 1 | 87.5% | 87.5% |
| video_segment | 1 | 87.5% | 100% |

## Every mismatch in the final run

| Case | Field | Ours | Reference | Cause |
| --- | --- | --- | --- | --- |
| case_05, 06, 07, 09, 10, 11, 13, 14, 16, 17, 18, 19, 20, 22, 23, 26, 29 (allocation, claim_check and other types) | comparisons | 1 proposed test | none | Model choice. The question did not ask for a test (the parser found no `ab_test_proposal`). The planner adds one when more evidence could change the plan, which the problem statement allows. The reference leaves it out. |
| case_21, 28, 31 (capacity_check) | comparisons | 1 proposed test | none | Model choice, as above. |
| case_17 | creative | 1 recommendation | none | Model choice. The question checks a claim and the agent also suggested a copy edit. |

In total that is 20 extra unrequested tests and 1 extra creative recommendation. None changes an allocation, a
metric or a limit check.

## What the phase 8 / 8b / 9 fixes changed on the samples

- **case_09 allocation now matches.** Before, the agent reused one ad in both markets; now it uses ad_40 in New York
  at $4.29, as the reference does. This comes from fresh sampling of the same prompt; no code fix targeted it.
- **case_01 and case_34 citations are now valid.** Before, they cited video segments from deliveries in other
  cases' markets. The phase 8 fix limits `tools.get_creative` to the case's own scopes.
- **case_32 completed-test analysis is restored (phase 9 fix).** The agent analyzed ab-test_32 correctly as a
  full-ad comparison (`varied: ["Full still creative; cup framing was not isolated"]`). The verifier rule
  `cmp.element_not_isolated` flagged any single `varied` entry as credit to one element. The repair turn could not
  satisfy it, and the safe fallback dropped the analysis the request asked for. Now a single entry that says the
  full or whole ad changed (or that the change was not isolated) is accepted. Crediting one element of a
  multi-change test is still flagged. Test: `test_full_ad_comparison_with_one_varied_entry_is_not_flagged`.
- No field got worse because of a code change. The claim_check case went from 87.5% to 75% because of case_17's
  extra creative recommendation, which is model sampling.

## Effect of the phase 9 fix on the submitted 500 rows

The same false positive caused 11 of the 12 verifier-fallback rows in the submitted `output.csv`: case_52, 58,
107, 161, 219, 355, 412, 449, 457, 565 and 579. In each, the model's `varied` entry says that the full ads were
compared. These 11 cases were rerun with `--fresh` as run id `5b-full-9b` ($0.22) and merged with `--finalize`.
All 11 passed verification with no repair turn and no fallback, and every one now carries the model's analyzed
comparison next to its proposed test. Allocations are unchanged.
- Verifier-fallback rows in the submission went from 12 to 1. The one left is case_170, where the brief is written
  as an edit of ad_107.
- Evaluator (all 500, judge on): 463 PASS / 37 WARN / 0 FAIL, the same totals as before. The judge scores of the 11
  moved both ways. case_579 went from 2/5 to 5/5 (WARN to PASS) and case_355 went from 3/5 to 2/5 (PASS to WARN).
  All 11 pass every deterministic check.
- `check_output` OK. `scripts/audit_output.py`: 0 issues over 7,424 citations, budgets, caps and ad limits.
