# STATE

## Phases 0-2 done (setup, data layer, LLM client + caps + A/B + creative inspector)
- Data layer: db/tools/metrics/evidence; sample metric match 270/270 (100%); evidence pack median ~1.4K, max ~2.9K tokens.
- Added in phase 2: llm.py (Groq reasoning + fallbacks, Gemini vision + sibling fallbacks, throttle, retries, ledger), fundable caps, A/B summaries, get_creative, creative cache (code/creative_cache/creatives.json, resumable via scripts/build_creatives.py).
- Tests: 23 pass (mocked models only).
- QUOTAS (critical): Groq qwen/qwen3.8-27b = 8K tokens/min and 200K tokens/DAY; gpt-oss models have separate quotas, also 8K TPM. Gemini free tier = 20 requests/day PER MODEL (lite models still have quota). 500 cases need token-lean calls and multiple days or paid tiers.
- Creatives: 76/88 files cached at phase 2 close (11 Gemini 3.8, 22 3.6, 27 3.5-lite, 14 qwen, 2 others); rerun build_creatives.py to resume.
- Use `.venv/Scripts/python`; heredoc backslash escapes get mangled, so use Write/Edit for code containing backslash-n.

## Next: Phase 3 (agent core): parser, planner, writer, traces
