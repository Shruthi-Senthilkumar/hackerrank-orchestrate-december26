# STATE

## Phases 0-16 done (16: docs, independent recompute, B1-B3 accepted on 4-run means, 62 rows rerun as top5-b, viewer decision cards)
- Submitted run 5b-full: 500 rows, 0 degraded, $6.30 incl. 19 audit reruns; usage_report matches the ledger exactly.
- Phase 8 defects fixed: (1) video segments taken from other cases' deliveries (tools.get_creative now filters by case scopes; 12 cases rerun, allocations unchanged); (2) safe_fallback kept an empty repair rationale (now code-written; case_627 rerun); (3) tests importing scripts/ now skip in a code.zip checkout; (4) README gains tests + submitted cost; (5) package_submission --transcript-only.
- Audit scripts: scripts/audit_output.py (0 issues: budget, unalloc, eligibility, scope caps, ad limits, 7,422 citations in scope and dated by as_of), scripts/secret_scan.py (repo, zips, nested zips), scripts/check_log.py.
- evaluation.md records every evaluator/verifier change after the first pass. redteam --live 6/6.
- Phase 8b: two verifier false positives fixed (split Scene/Copy/CTA briefs; quotes from the cited source ad). main.py --fresh bypasses the response cache for the run's cases. case_170/176/283/384/528 rerun as run 5b-full-8b: 4 now PASS; case_170 still WARN (model wrote the brief as an edit of ad_107, which the brief rule does not count). 12 verifier-fallback rows. run_manifest.json composed by code/evaluation/compose_manifest.py (both run ids, reruns and reasons); usage_report covers 5b-full,5b-full-8b ($6.40). Evaluator 463 PASS / 37 WARN / 0 FAIL.
- 165 tests pass. Phase 10b: planner proposes a test only when asked; samples 93.1-93.4% -> 99.7-100% (case_09 excluded); 188 submitted rows rerun as tune-500 ($2.90); evaluator 463 -> 468 PASS, 0 FAIL; total $9.54 over 4 run ids. Phase 9: sample accuracy 93.0% overall, decisions 37/37 (code/evaluation/accuracy.md); verifier full-ad comparison fix ; 9b reran the 11 affected cases (run 5b-full-9b): all regain the analyzed comparison, verifier-fallback rows 12 -> 1, total cost $6.62 over 3 run ids. Upload after /exit and package_submission.py --transcript-only.

## Next: /exit, transcript-only package, upload
