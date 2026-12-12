# STATE

## Phases 0-6 done (6 = security audit + standout features, offline; live runs are phase 5b)
- Security: built-in security review run, 7 findings fixed (CSV formula cells, key echo in errors, parsed terms outside data blocks, case-id file names, LIKE wildcard in media citations, viewer HTML escaping, prompt/secret leakage in output); every control has a test; docs/SECURITY.md lists threat, control, file, test (a test checks the cited tests exist).
- Red team (code/evaluation/redteam.py): 6 attacks built in memory from sample cases, run with obedient mock models: 6/6 held; negative controls prove the checks bite; section kept in evaluation.md. `--live` repeats it on the real chain in 5b.
- Standouts (all code-computed): Wilson + Poisson intervals in decision_metrics and rows; risk notes and flip thresholds (secondary margin, cost at which funding shifts, better rows blocked by the limit, pending report dates) sent to the planner and stored in traces; test power (sample_size_per_arm, powered); run_manifest.json per run (linked from usage_report.md); static trace viewer (code/evaluation/viewer/*.html, 8 sample pages, CSP, no scripts); full README.
- Replays offline: check_samples 270/270 exact, suggestion 37/37, replay_traces on 8 stored traces, evaluator 7 PASS / 1 WARN / 0 FAIL. Tests: 88 pass (mocked). Pack max ~3.4K tokens (model view smaller).
- Heads-up: one real Groq call (free tier, case_01 plan, ~4.3K tokens) was made by accident when a run lacked OFFLINE=1; always export OFFLINE=1 offline.
- The planner prompt changed again, so cached sample outputs/traces are older than the code; refresh live in 5b.
- Open for 5b (needs keys): validate the OpenAI path on 5-8 samples, full 500 run (--workers 6), evaluator --judge, redteam --live, usage_report --run-id, viewer for scored cases, package_submission, upload.
- Use `.venv/Scripts/python`; use Write/Edit for code containing backslash-n (the shell tool mangles it).

## Next: Phase 5b (live runs, final reports, packaging)
