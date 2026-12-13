# Red-team review of the submission (strict evaluator view)

Reviewed: `build` at `25c2b0b`, with `output.csv` SHA-256 `f73e92c0…1a0b`. I made no model calls and spent $0.
Every probe was in memory or in `scratch/`: `facts*.py`, `probes*.py` and their outputs. `code/docs/EXCEPTIONS.md`
and `code/docs/INTERVIEW.md` do not exist, so no finding below was skipped as a known exception.

Point estimates are in final-score points (100 total). They are judgement calls, given as ranges.

## Headline defect (found by this review, missed by our evaluator)

**Ten net-value rows ignore the signed contribution terms that are in the data.** case_59, 145, 245, 282, 291,
343, 346, 470, 518 and 626 each say to "use the signed contribution terms for each ad" and to "project whole
qualifying outcomes by multiplying its reservation price by historical outcomes per historical ad dollar and rounding
down". The terms are in `ad_limits.reason`, published before `as_of`. For example, `ad-limit_737` for case_59 reads
"Contribution is $9.20 per qualifying order…", reported 2026-07-23 against an `as_of` of 2026-07-24.
`tools.get_test_term_texts` (`code/agent/tools.py:352-362`) only passes the parser notes whose reason matches
`%arm%` or `%quote%`. So the parser gets no unit values, every metric is `unavailable`, and all 10 rows spend $0.

Applying the question's own formula (`scratch/probes4.py`) gives:

| Case | Ours | Formula result (net = floor(budget × outcomes / spend) × (contribution − incentive) − budget) |
| --- | --- | --- |
| case_59 | $0 | fund ad_101 @ scope_340, +$46.65 |
| case_145 | $0 | fund ad_92 @ scope_389, +$343.00 |
| case_245 | $0 | fund ad_33 @ scope_449, +$45.00 |
| case_282 | $0 | fund ad_34 @ scope_471, +$68.75 |
| case_291 | $0 | fund ad_128 @ scope_475, +$88.40 |
| case_343 | $0 | fund ad_82 @ scope_500, +$89.40 |
| case_346 | $0 | fund ad_93 @ scope_504, +$396.85 |
| case_470 | $0 | leave unallocated (both projections negative): our decision is right, but the metrics should be `projected` values, not `unavailable` |
| case_518 | $0 | fund ad_127 @ scope_594, +$70.95 |
| case_626 | $0 | fund ad_81 @ scope_649, +$109.10 |

That is **9 wrong allocations and 10 wrong metric blocks**. Our evaluator gave 9 of the 10 PASS, mostly with judge
5/5. It trusts the agent's "no terms were given", because it rebuilds evidence with the same agent tools
(`code/evaluation/main.py` imports `agent.evidence` and `agent.tools`). `independent_audit.py` checks only limits and
citations, not missed evidence.

## 1. Marks lost by rubric part

### Code (30%): about 4-6 points lost

| # | Cause | Evidence | Est. loss |
| --- | --- | --- | --- |
| 1 | Keyword-gated retrieval of signed terms (rigor and robustness). Free-text notes reach the parser only when they contain "arm" or "quote", so contribution terms, clearance notes and similar wording are lost silently. This is the root cause of the headline defect. | `code/agent/tools.py:352-362`; `scratch/probes3.py` shows 12 net-value cases with terms in `ad_limits` and no parsed unit values | 1.5-2 |
| 2 | The evaluator shares the agent's blind spots (rigor). It imports the agent's evidence builder and verifier, so it cannot detect evidence the agent never retrieved. The judge sees only what the agent wrote and scored the wrong holds 5/5. | `code/evaluation/main.py` (imports `agent.evidence`, `agent.verifier`); verdicts for the 10 rows above | 1.5-2 |
| 3 | Brittle keyword heuristics, and serialisation that drops required nulls (prompt and tool craft). `isolates_element` needs the literal words audience, placement and offer, so "same price" fails. The full-ad and brief checks are regexes. `model_dump(exclude_none=True)` removes `"comparison_id": null` and `"ad_variant_id": null`, which the field guide requires. A strict `<` or `>` operator raises `ValueError`. | `code/agent/metrics.py:94-98` and `:33-42`; `code/agent/verifier.py` (`_FULL_AD` and the brief regex); `code/agent/planner.py:447,458`; probes P1 and P10 | 1-2 |

### Output (30%): about 4-6 points lost

| # | Cause | Evidence | Est. loss |
| --- | --- | --- | --- |
| 1 | The net-value "projected booking" family is wrong: 9 allocations and 10 metric blocks, as in the headline. Every row of this question type is affected, so a hidden set with the same family loses all of them. | table above | 1.5-2.5 |
| 2 | Schema deviations. 178 proposed comparisons (all of them) have no `comparison_id` key; the reference and the field guide use `null`. 20 new-creative brief items have no `ad_variant_id` key; the guide says to use a `null` ad ID. The `partial_window` and `projected` statuses are never used, even where the question asks for a projection. | `scratch/facts3.py`; output.csv check: 0 of 178 proposed comparisons carry the key, against 7 of 7 in the reference | 1-2 |
| 3 | Model-driven holds and leftovers. 9 rows hold the whole budget on qualitative grounds that a strict grader may not accept: case_78, 89, 222, 246, 379, 437, 513, 614 and 639 ("edit required before flight", "clearance not verified"). 55 rows still carry a test the question did not ask for. 4 rows lack `fits_deadline` despite a result date. | `scratch/probes5.py`; WARN triage in `evaluation.md` | 1-1.5 |

"Justification cap": rationales are capped at 3 sentences plus a change line. That is good for the cap, but on
the 10 net-value rows they justify a wrong decision confidently ("neither reservation has a verified net value"),
which the judge rewarded.

### Transcript (10%): about 1-2 points lost

| # | Cause | Evidence | Est. loss |
| --- | --- | --- | --- |
| 1 | Turns are summarised rather than logged verbatim. Several user turns in this session have no entry of their own (the full-run start and the status questions); this is admitted in an entry but still a gap. | `log.txt`: 23 dated entries for many more user turns; `scripts/check_log.py` | 0.5-1 |
| 2 | The session-start entry for this session was written late and is marked so. There is no phase 7, which reads as a gap. | `log.txt` (the "session start above was written late" entry) | 0.3-0.5 |
| 3 | The transcript ZIP must be rebuilt after `/exit` to include the final session. If that is forgotten, the trace is stale. | `package_submission.py --transcript-only` | 0-0.5 |

### Interview (30%): about 3-6 points at risk

| # | Cause | Evidence | Est. loss |
| --- | --- | --- | --- |
| 1 | No interview prep document (`code/docs/INTERVIEW.md` is missing). The submission has a long phase history (4 run ids, several reverted tunings), and it has to be told crisply. | file missing | 1-2 |
| 2 | The prompt and verifier were tuned against the 37 samples, so "99.7-100%" invites overfitting questions. The two sample runs differ by about 3 cases on creative presence, and the judge varies by about 1 PASS on the same output. Explaining that the noise floor exceeds some accepted gains will be hard. | `accuracy.md` (phase 10b / 11); `evaluation.md` evaluator-change list | 1-2 |
| 3 | The headline defect is the question an interviewer will find: "why does case_59 leave $135 unallocated when the contribution is in `ad_limits`?" Today the honest answer is a retrieval filter. | headline section | 1-2 |

## 2. Hidden-test edge cases handled wrongly or not covered

| # | Input likely in hidden rows | What happens (probe) |
| --- | --- | --- |
| 1 | Net value with signed per-order contribution in `ad_limits` notes and no `outcome_value_usd` | The terms never reach the parser; the metrics are `unavailable` and the budget is held. 10 of 10 such scored rows are affected (`probes3/4.py`). |
| 2 | "Project outcomes at the reservation price × historical outcomes per dollar, round down" | Not implemented: the code reports historical pooled net value and never the `projected` status (`evidence.py:_pooled`). |
| 3 | Strict secondary operator `<` or `>` | `metrics.meets_limit` raises `ValueError: unsupported operator` (probe P1). The case fails and gets a degraded row. |
| 4 | Shared or combined cap stated in the question on an allocation-only question | There is no shared-cap logic anywhere (`grep shared` in `code/agent` finds nothing). Such a question goes to the lite path, which accepts the code suggestion, so spend can exceed the cap. All 19 scored shared-cap rows happened to take the full path, where the model fixed it (10 overrides). |
| 5 | Outcome count present but its window not yet settled (`settles_on > as_of`) | Status `partial_window`, but `metrics.pool` turns the value to null (probe P3). The field guide says a partial-window value should be reported with that status. No current row has this; a hidden one would lose the value. |
| 6 | An arm or row pooling a confirmed delivery and a pending one | The whole pool becomes null and pending (probe P4). The confirmed part is lost from the metric. A strict reading may want "confirmed so far" in the finding. |
| 7 | A test's held-fixed text with synonyms ("same price", "identical promo", "same feed slot") | `isolates_element` returns False (probe P10), so element credit is refused, or the verifier flags a correct analysis. |
| 8 | A new-creative brief with no base ad | `ad_variant_id` is omitted rather than `null` (`planner.py:458`). 20 current rows are affected. |
| 9 | A proposed test | `comparison_id` is omitted rather than `null` (`planner.py:447`). 178 of 178 current proposals are affected. |
| 10 | Result-date terms given only as a clearance date in a signed note, or as a choice between two quote slots | The parser misses them and `fits_deadline` is not computed. 4 current rows: case_138, 426, 433, 459. |
| 11 | Ties on the primary metric between two eligible ads in one scope | The tie-break is implicit (sort order). 28 funded rows are exact ties (`sensitivity` section), and a grader with a stated tie-break (lower secondary, lower spend) can differ. |

## 3. Where the model's answer changes output.csv

| Decision point | Rows exposed | Most likely wrong now |
| --- | --- | --- |
| Parser: `asks_for` and question type (routes lite or full, decides required content) | 500; 177 lite | Rows where the routing hid a constraint. Not seen in this data, but the shared-cap risk above. |
| Parser: per-ad unit values (net value) | 16 rows without `outcome_value_usd`; 6 parsed, 10 missing | **case_59, 145, 245, 282, 291, 343, 346, 518, 626** (wrong allocation); case_470 (wrong metric status) |
| Parser: test terms (price, dates, sample) | 18 priced, 6 dated | case_138, 426, 433, 459 (no `fits_deadline`) |
| Planner allocation override (final ≠ code suggestion) | 32 | 10 shared-cap corrections (likely right); 13 ad swaps for creative requirements (plausible: case_61, 64, 75, 93, 157, 171, 267, 304, 326, 407, 452, 454, 516); **9 full holds (contestable): case_78, 89, 222, 246, 379, 437, 513, 614, 639**; case_625 partial |
| Creative recommendations | 188 rows | case_17 and similar: extra recommendations where none was asked |
| Comparisons (findings, designs, decision rules) | 274 entries in about 200 rows | 55 rows with an unrequested test (verifier rule: a creative edit needs a test) |
| Evidence-ref details and rationale | 500 | the 10 net-value rationales above |
| Repair turn or safe fallback | 1 fallback row (case_193) | case_193 |

## 4. Ambiguous requirements

| Sentence (problem statement or field guide) | Reading the code chose | Likely strict reading | Rows that differ |
| --- | --- | --- | --- |
| "Leave unsupported spending unallocated" | The model may hold the whole budget on qualitative doubt (clearance, edit-first) | Hold only when the data shows no eligible, passing row | 9 holds (§3) |
| `projected`: "the value comes from a forecast" | Never used; net value is historical | Use it when the request asks for a projection | 10 |
| `partial_window`: "covers part of the window" | Value nulled when pooled | Report the value with that status | 0 now; hidden risk |
| "Use a null ad ID for a new idea" / "use a null comparison ID" | The key is omitted | `null` present | 20 + 178 entries |
| "Give a specific element credit only when the comparison isolates it" | Held-fixed must name audience, placement and offer by keyword | Judge by meaning (price = offer, slot = placement) | unknown; probe P10 |
| "When more evidence would change the decision, recommend a future A/B test" | Since 10b: only when asked; 55 rows still propose via the edit rule | Either reading is defensible; the samples propose only when asked | 55 |
| "Use supplied peer performance as a benchmark only when goal, audience and window are comparable" | Code checks the event and secondary metric; the model judges audience and window | Same, with a stated rule | small |
| "If the request gives a date…, include the time for delivery and reporting" | Needs every quote term; otherwise only a text explanation | A computed date or an explicit "cannot compute" field | 4 |
| Rounding "the way the samples do" (Python half-even on floats) | `r2(6.625) = 6.62` | Half-up gives 6.63 | rare; matches the samples |
| Pending evidence: "pending counts use null" with pooled arms | The whole pool is null | Null for the pending part only | hidden risk |
| case_09 pattern: "reuse one message" and "price independently" | Varies between runs | Independent pricing per market | 1 sample; 1 scored row with reuse wording (case_457) |

## 5. What a 90-point submission would have that this one lacks (ranked by points)

1. **Fix the net-value family (+2 to 3).** Retrieve every signed note for the case's scopes published by `as_of`,
   not keyword-filtered. Parse the contribution per ad and scope. Implement the request's projection formula in code
   and emit `projected` values.
2. **An interview pack (+2 to 4).** `INTERVIEW.md` covering the architecture diagram, where the LLM decides and
   where code decides, the known failures with numbers (this review), the noise floor (sample runs differ by about
   3 cases; the judge by about 1 case), and why each tuning step was kept or reverted.
3. **A truly independent evaluator (+1.5 to 2).** Recompute the expected decision from raw tables for the
   formulaic families (cost per outcome best-first, net value projection, caps) without agent imports, and flag
   any hold where a passing row exists. It would have caught the headline defect.
4. **Exact schema (+1 to 2).** Emit `comparison_id: null` and `ad_variant_id: null` instead of dropping keys; use
   `partial_window` and `projected` where they apply; accept strict operators.
5. **General constraint handling in code (+1).** Shared or combined caps stated in the question, two-slot test
   quotes, and clearance-date start dates, so the lite path is safe and `fits_deadline` is always computed.
6. **Evidence-bound overrides (+0.5 to 1).** A full hold should require a cited data id showing ineligibility or
   failure. "Not verified" alone should not unallocate the budget.
7. **Transcript completeness (+0.5 to 1).** One entry per user turn, verbatim prompts where allowed, no late
   session starts.

## Probe index

- `scratch/facts.py`: status mix, unallocated rows, lite path, overrides (32), question types.
- `scratch/facts2.py`: field coverage against the samples; every A/B test available at the cutoff is analysed
  (0 missing).
- `scratch/facts3.py`: `comparison_id` key 0/178 against 7/7; priced and dated tests.
- `scratch/probes.py`: P1 strict operator crash, P3/P4 pooling nulls, P10 held-fixed synonyms, P12 rounding.
- `scratch/probes2-4.py`: the net-value terms and the formula results above.
- `scratch/probes5.py`: the 32 overrides with their reasons.
- `scratch/probes6-7.py`: shared caps (19 questions, all on the full path, none over cap).
- `scratch/probes8.py`: reuse wording; the 10 projection rows (all `unavailable`, $0).
