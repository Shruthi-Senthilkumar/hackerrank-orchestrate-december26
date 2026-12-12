# STATE

## Phase 0 (setup): done. Phase 1 (data layer + evidence tools): done
- Fixed devlog guard (real-looking keys only), config (VISION_MODEL default gemini-3.8-flash, no .env loading), README run commands.
- Added: scripts/survey_db.py, scripts/check_samples.py, docs/data_notes.md (survey + discovered rules).
- Added: code/agent/{db,tools,metrics,evidence}.py; code/tests/test_data_layer.py (13 tests pass).
- Sample check: ad x scope metrics match 270/270 = 100% of sample_output.csv decision_metrics.
- Evidence pack size over 500 scored cases: median ~1.2K tokens, p90 ~1.7K, max ~2.3K (< 4K target).
- Use `.venv/Scripts/python`; heredoc backslash escapes get mangled, so use Write/Edit for code with "\n".
- Not covered yet: allocation limits math (scope max_spend + ad limits), net_value unit-value parsing from question text,
  creative/media inspection, A/B comparison analysis, test cost/timing.

## Next: Phase 2 (planner)
- Allocation optimiser in code (caps, limits, budget), LLM parses question terms and chooses creative/test ideas, verifier checks.
