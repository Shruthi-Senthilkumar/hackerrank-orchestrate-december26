# STATE

## Phases 0-5a done (5a = offline build; live runs are phase 5b)
- Router (llm.py): providers openai/groq/cerebras/mistral via the openai SDK, gemini for vision; chains PLANNER/LITE/JUDGE/VISION from env; keyless providers skipped; strict structured outputs for OpenAI when the schema allows; PRICES + SPEND_CAP_USD (30) + CASE_CAP_USD (0.25); run_id, cost, cached tokens in every ledger line; OFFLINE=1 refuses non-cached calls; thread-safe ledger/cache (atomic writes), per-provider throttles, thread-local sqlite connections.
- main.py: --workers (default 6), --run-id, per-case trace checkpoint, progress file, resume; a failed retry never overwrites a good trace.
- Phase 4 flaws fixed (verified by scripts/replay_traces.py on the 8 stored traces, no model calls): parser re-asks when asks_for is empty and the planner declares asks_for if still empty; template test only for an explicit test ask and marked in the trace; pre-submit checklist (top-5 violations) in the prompt; every dropped citation logged; evidence refs now cover every reported row.
- New: code/evaluation/{main,check_output,usage_report}.py, scripts/{check_output,usage_report,replay_traces,package_submission}.py. Evaluator on the 8 sample outputs: 7 PASS, 1 WARN, 0 FAIL; calibration vs worked plans: allocations/unallocated/metrics/statuses 8/8. package_submission --dry-run runs; its only problems are the expected ones (no output.csv, no scored traces yet).
- Tests: 68 pass (mocked, OFFLINE-safe). Sample outputs/traces here are from phase 4 (gpt-oss-120b, free tier); refresh them live in 5b.
- Open for 5b (needs keys): run 5-8 samples live to validate the openai provider path (structured outputs, max_completion_tokens, no temperature); full 500-case run with --workers 6; evaluator with --judge; usage_report --run-id; final README; package_submission; upload.
- Use `.venv/Scripts/python`; use Write/Edit for code containing backslash-n (the shell tool mangles it).

## Next: Phase 5b (live runs, final README, packaging)
