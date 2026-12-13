# Known limitations (accepted exceptions)

Each entry gives the evidence, the effect size on the submitted `output.csv` (500 rows), why it was accepted, and the
fix it would need. The numbers come from `evaluation/evaluation.md`, `evaluation/accuracy.md`,
`evaluation/usage_report.md`, `run_manifest.json` and `review/redteam.md` (in the repository).

| # | Limitation | Evidence | Effect | Why accepted | Fix it would need |
| --- | --- | --- | --- | --- | --- |
| 1 | **Ambiguous "reuse one message" vs "price each market independently"** (the case_09 pattern) | Sample case_09 says both. Across the four recent fresh sample runs, the reference reading (ad_40 in New York) appeared once (base-37a). The others reused ad_38. | 1 sample case; 1 scored row with reuse wording (case_457) | Both readings are defensible, and the plan explains its choice. Forcing one reading would be tuning to a single sample. | A parser flag for "reuse" vs "independent" and a code rule for which wins when both appear. |
| 2 | **Creative-presence noise between identical runs** | With the same code and inputs, creative presence over 36 sample cases was 35, 36, 35, 36 (tune and base runs), then 32 and 35 (fix14-37, fix14-37b). | About ±3 of 36 cases per run (8%) | The model decides whether to add an optional creative note. The noise is larger than most single changes, so accept/revert rules use run means (phase 16). | Make optional creative notes a code decision (only when asked, or when a cited creative detail changes the decision). |
| 3 | **Judge-only WARNs** | All 31 of the current 31 WARN rows pass every deterministic check, and only the judge model scored them 2/5 or lower. | 31 rows (6.2% of 500) | The judge sees the row, not the raw data. Its reasons usually name a figure it is not shown, such as a scope cap. These are documented, not changed. | Pass the judge the scope caps and limit notes the plan cites, or a structured claim list it can verify. |
| 4 | **Judge noise** | On the same `output.csv`, the judge has given 466-469 PASS across passes (tables in `accuracy.md` and `evaluation.md`). | ±2 PASS | Cache misses re-ask the judge, and the model is sampled. Acceptance rules allow 5 PASS. | A temperature-0 judge (where supported) or a majority of 3 judge calls per case. |
| 5 | **Rows carrying an unrequested test** (fixed in phase 16) | 55 rows have a proposed test the question did not ask for. A verifier rule requires a proposed test whenever a creative edit is recommended, and the repair turn then adds one. | 55 rows (11%) | Removing the rule failed the two-run sample check in phase 11 (creative presence 33-34 vs 35-36). Re-tested in phase 16 with 4-run means (see the Phase 16 notes). | Require a test with an edit only when a test is asked for (the phase 16 item B1). |
| 6 | **Brief written as an edit of an existing ad** (case_170 framing) | The verifier counts a new-creative brief only for items with no ad id. case_170 once wrote Scene / Copy / CTA items naming ad_107. After the phase 10b rerun, case_170 passes, but the rule is unchanged. | 0 rows now (latent) | The phase 11 change failed the two-run check, and no sample question asks for a new brief, so it cannot be validated on samples. | Accept briefs naming a base ad when scene, copy and CTA are all present (item B2). |
| 7 | **Test-timing parser gaps** (fixed in phase 16) | 4 rows (case_138, 426, 433, 459) give a result date, but `fits_deadline` is not computed. In two, the start date is given only as a talent-clearance date. The other two offer a choice between two quote slots. | 4 rows | The plan explains the timing in words. The parser patterns are narrow (item B3). | Parse a clearance date as the start date, and evaluate each quote slot. |
| 8 | **Budget held on qualitative grounds** | 9 rows hold the whole budget although the code suggested an allocation: case_78, 89, 222, 246, 379, 437, 513, 614, 639. Reasons include "edit required before flight", "clearance not verified" and "promotion date expired". | 9 rows ($1,230 held) | Several cite real constraints from the request text. Others rest on a lack of evidence rather than on a cited data id. A strict grader may disagree with either. | Allow a full hold only with a cited data id showing ineligibility or a failed limit (item B4: analysis). |
| 9 | **The output combines seven run ids** | `run_manifest.json` lists `5b-full` (500, plus 19 audit reruns), `5b-full-8b` (5), `5b-full-9b` (11), `tune-500` (188), `fix14-nv` (10), `top5-b` (62) and `rat-fix` (2 rationale-only), each with its reason. | Rows from targeted reruns: see the manifest | Each rerun followed a verified code fix and used `--fresh`. Every case's row is its latest trace. `--finalize` rebuilds the identical CSV. | A single clean full run on the final code (about $7) would remove the mix. It was not done, to avoid re-sampling 500 rows near the deadline. |
| 10 | **Statuses** | The output now uses `projected` (10 net-value rows). `partial_window` is computed but nulled when pooled, and no current row has one. | 0 rows now | No data row has a partial window. | Report the partial value with its status when the pool has no pending part. |
| 11 | **Shared caps stated only in the question** | There is no code support for a cap shared across ads. All 19 such scored rows took the full path, and the model applied the cap (10 overrides). A lite-path case would not. | 0 rows now (latent) | It was caught by the model on every current row. | Parse the shared cap into a code constraint for the best-first fill. |

## Phase 16 notes

Results of the phase 16 items, measured with the mean of 4 fresh sample runs for the baseline and 4 for the change.
case_09 is excluded and reported separately.

- **#5 Unrequested tests: fixed (B1, accepted).** The agent verifier requires a test with a creative edit only when a
  test is asked for. The 4-run means were equal on every field. Creative presence was 34.75 against 34.50 (runs:
  36, 34, 36, 33 against 35, 36, 32, 35). case_09 reused ad_38 in all 8 runs. Rows with an unrequested test went from
  55 to 0.
- **#6 Brief as an edit of an existing ad: fixed (B2, accepted with B1).** The rule now counts items naming a base ad
  when scene, copy and CTA are present. No sample asks for a brief, so the samples could only show it does no harm.
- **#7 Test-timing parser gaps: fixed (B3).** A code fallback fills empty terms from signed notes: a clearance date
  becomes the start date, and of two quote slots it takes the largest feasible one, or else the largest. It changes
  exactly these 4 scored cases and no sample case. Results: case_138 settles 2026-12-13 (fits); case_426 settles
  12-14 (late); case_433 Accelerated settles 02-25 (fits); case_459 has no feasible slot (Standard, 02-26, late).
- **#8 Budget holds (B4, analysis only, unchanged).** After the reruns, case_89 funds ad_33 as the code suggested.
  8 holds remain: case_78, 222, 246, 379, 437, 513, 614, 639 ($1,080). Each cites ad, scope or test ids and a
  constraint stated in the request: an edit required before flight, a production-clearance check, an approved
  product card, an expired promotion date, or a locked image with the wrong store address. Worked plan case_34 also
  holds the whole rollout on creative grounds ("Hold the rollout and test the pickup selector as the opener"), so
  the samples do not support forcing an allocation. The fix (a hold only with a cited data id showing ineligibility)
  stays a proposal.
- **Reruns:** 62 scored rows were rerun with `--fresh` as `top5-b` and merged with `--finalize`. 2 allocations
  changed, both now matching the code suggestion: case_75 (ad_54 instead of ad_55) and case_89 (funded instead of
  held). There are 0 verifier-fallback rows. The evaluator went from 466/34/0 to 469/31/0.
