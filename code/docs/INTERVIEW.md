# Interview brief

## One-page pitch

A budget-allocation agent for 500 client requests. **Code does every number. The model reads the question and writes
the judgement.** For each request, the code builds an evidence pack cut at `as_of`: scopes, deliveries, outcome and
secondary reports, A/B tests, creatives and signed notes. It computes every metric, interval, cap and status, and
proposes a best-first allocation. A model then either confirms it (the lite path, which writes the rationale only) or
overrides it with cited ids (the full path, which also writes creative edits, comparisons and test designs). A
verifier checks every row against about 30 rules. One repair turn is allowed, then a code-only safe fallback.

- **Sample accuracy:** 99.7% of scored fields (36 cases; case_09 is excluded as ambiguous). Phase 5b scored 90.9% and
  phase 9 scored 93.0%.
- **500 scored rows:** 469 PASS / 31 WARN / 0 FAIL from my evaluator. 0 violations in 10,395 independent audit
  checks.
- **Cost:** about $10.74 for all agent runs (about $0.021 per request), plus about $0.45 for judge runs.

## Architecture

```
CSV row → parser (model + code guard) → evidence (code, as_of cut) → suggestion (code: best-first fill)
        → lite: model writes the rationale  |  full: model may override with cited ids, adds creative and tests
        → verifier (code, ~30 rules) → 1 repair turn (model) → safe fallback (code) → writer (code) → output.csv + trace
```

## Design decisions and the alternative rejected

| Decision | Alternative rejected | Why |
| --- | --- | --- |
| Code computes all metrics, caps and amounts | Let the model do the arithmetic | The models make arithmetic and rounding errors; code is exact and testable. |
| Code proposes the allocation; the model overrides only with cited ids | The model plans freely | It gives deterministic decisions and keeps the model for what code cannot read (constraints in prose, creative fit). |
| Lite path for allocation-only requests with a clear winner (177 rows) | One full call for every row | Cheaper and less variance, with the same decision. |
| A verifier plus one repair turn, then a code-only fallback | Retry until valid | It bounds cost and latency; the fallback is always valid. |
| Every query cut at `as_of`; pending values are `null` | Use the latest data | The task requires the cutoff, and leakage is the worst failure. |
| Read-only SQLite (`mode=ro`); dataset text wrapped as data | Free tool use | Prompt injection in ad copy is real; the red team holds 6 of 6 attacks. |
| Accept or revert each change by sample runs, not by intuition | Ship every plausible fix | Several "obvious" fixes made a field worse; noise is about 3 cases. |

## Bugs found and how

| Bug | How it was found | Fix |
| --- | --- | --- |
| Out-of-market video evidence: video segments from other cases' deliveries | Phase 8 audit script: every citation must belong to the case's scopes (27 hits in 12 rows) | `get_creative` filters by the case scopes; 12 rows rerun |
| Verifier false positives (split briefs, quotes from the source ad, full-ad comparisons) | Residual violations and fallback rows read case by case; 11 of 12 fallbacks came from one rule | Rules fixed with tests; 16 rows rerun |
| Net-value terms filtered out (10 rows spent $0) | My own strict red-team review: the 10 "project" questions all had `unavailable` metrics, yet the terms were in `ad_limits` | The note filter lets contribution terms through; the projection formula is in code; 10 rows rerun, 9 now fund |
| Null keys missing (`comparison_id`, `ad_variant_id`) | Red-team schema comparison against the reference (0 of 178 vs 7 of 7) | The writer re-inserts them; applied on `--finalize`, no rerun |

## The guarded-experiment method

1. Record the baseline: output and trace hashes, evaluator counts, and sample accuracy over several fresh runs.
2. Change one thing, with a test.
3. Run the samples fresh. Accept only if no field is worse: phase 10 used 2 runs; phase 16 uses the mean of 4 runs
   because creative presence varies by about 3 cases between identical runs. case_09 is reported separately.
4. If accepted, rerun only the affected scored rows with `--fresh`, merge with `--finalize`, then audit and evaluate.
   Revert if PASS drops by more than 5 or any FAIL appears.
5. Reverted experiments are documented. Phase 11 reverted two verifier changes; phase 10 reverted once, before the
   noise was understood.

## 15 hard questions

1. **What is hardcoded?** No case ids or answers. The thresholds are named in `agent/config.py`: money tolerance,
   the near-tie for the lite path, and timestamp tolerance. The parser guard drops any number not in the text.
2. **Did you overfit to the 37 samples?** The prompt was tuned on them, so the 99.7% is optimistic. The defence: the
   500-row checks are independent, the audit and recompute share no agent code, and several sample-guided changes
   were reverted.
3. **Where can the model change `output.csv`?** The parser (routing and unit values), overrides on 32 rows, creative
   and comparison text, and the rationale. Every override must cite ids and pass the verifier. Amounts are always
   code.
4. **Why five run ids instead of one clean run?** Each rerun followed a verified fix on the rows it affected, using
   `--fresh`. `run_manifest.json` lists every case and reason, and `--finalize` rebuilds the identical CSV from the
   traces.
5. **Why was the judge widened?** It saw 6 funded rows and the rationale, so it scored 216 of 500 plans 2/5 for
   figures it was never shown. With the budget, allocations and intervals, WARNs fell from 233 to 43.
6. **Can the judge be trusted?** Only as a soft signal: it varies by ±2 PASS and gave the 10 wrong net-value rows
   5/5. Verdicts rest on deterministic checks, and the judge only adds WARNs.
7. **How do you know there's no leakage past `as_of`?** Every query filters `reported_on <= as_of`. The audit and
   the independent audit re-check all 7,381 citations, and future-dated ids are rejected (red-team attack C).
8. **What happens on a 401 or the spend cap?** The run stops; it doesn't degrade 500 rows. Other failures write a
   degraded row from the code plan, marked in the trace and the evaluator.
9. **Biggest remaining weakness?** Optional model content (creative notes, unrequested tests) and 9 full holds on
   qualitative grounds; see `EXCEPTIONS.md`.
10. **Why not let the model allocate freely?** Code best-first fill is exact and reproducible, and the model adds
    value only where prose matters, such as shared caps or creative requirements. It fixed 10 shared-cap rows by
    override.
11. **How is prompt injection handled?** Dataset text goes inside delimited DATA blocks, and the verifier rejects
    allocations outside the evidence. The red team holds all 6 attacks with mock models that obey the attacker.
12. **How did you find the net-value bug so late?** My evaluator rebuilt evidence with the agent's own tools, so it
    shared the blind spot. A strict outside-view review found it. Lesson: independent checks must not import the
    agent; hence `independent_audit.py` and `recompute_check.py`.
13. **What did a run cost?** About $0.012 per request on the full run; $10.74 over all agent runs; judge runs about $0.45.
14. **Is the output reproducible?** Exactly, from the traces (`--finalize`, verified by hash). A fresh rerun
    re-samples the model, so wording and a few borderline choices can differ. Amounts and metrics are code.
15. **What would you do with one more day?** One clean full run on the final code, a code rule for optional creative
    notes, shared caps in code, and a 3-vote judge.
