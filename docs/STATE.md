# STATE

## Phases 0-6c done; phase 5b live runs done (full 500 run complete, packaging not yet built)
- 5b smoke: 37 sample cases live, 36/37 match reference (case_09 differs: question says price independently but also reuse one message; left alone).
- 5b full run (run 5b-full, 6 workers): 500 rows, 0 failed, 0 degraded, $6.03 (~$0.012/case), 2.2% fallback calls, verifier fallbacks 17/500, residual violations 7, lite 177 / full 323, ledger total $6.65.
- Judge fix: gpt-6-luna judge hit length at max_tokens=250 (33/37 calls); now 1000.
- Evaluator on 500 with --judge: 267 PASS / 233 WARN / 0 FAIL. The 10 FAILs were an evaluator edge case (requested secondary metric has no report, so null/unavailable is correct); fixed in evaluation/main.py with tests (code/tests/test_phase5b.py). 157 tests pass.
- usage_report.md written for run 5b-full; package_submission --dry-run: 0 problems.
- Triage: 205/233 WARNs were judge 2/5 from too little judge input (no budget, allocations, intervals); judge payload widened. 20 were a too-strict limit-citation check; now accepts limit number or limit words. Evaluator now 457 PASS / 43 WARN / 0 FAIL (33 judge<=2, 6 requested_content, 6 residual violations, 4 test timing; not fixed). redteam --live 6/6 held. Viewer: 537 pages.
- Open: upload.
- Heads-up: `export OFFLINE=1` for offline sessions.

## Next: upload
