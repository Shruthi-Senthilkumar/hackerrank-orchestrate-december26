# STATE

## Phases 0-3 done (setup, data layer, LLM client + creatives, agent core)
- Phase 3 added: parser.py (LLM parse + number guard), planner.py (tools allow-list, compact model view, code-built suggested allocation, clip/re-pour, test pricing, refs), writer.py, traces, main.py CLI, llm response cache (code/.cache/llm), scripts/{compare_samples,check_suggest,media_gaps}.py.
- Media gaps: 0 of 500 scored cases involve an un-inspected ad (84 cache entries; 4 of 88 files unused by scored cases or duplicates).
- 5 sample cases (case_19,12,636,34,01) with openai/gpt-oss-120b: allocation 5/5 exact, unallocated 5/5, metrics 100%, comparison statuses 4/5 (case_19 has an extra creative rec).
- Deterministic suggest_allocation matches 37/37 sample allocations offline (ranks by cost / outcomes / net value per dollar, pours best-first within caps).
- Tokens per case: plan ~3.3K + parse ~1.2K = ~4.6K uncached (500 cases ~ 2.3M tokens). Groq limits: 8K TPM and ~200K tokens/day per model, so expect several days or a paid tier; reduce by skipping the model where code is sure.
- Tests: 35 pass (mocked models only). Today REASONING_MODEL=openai/gpt-oss-120b (qwen quota was spent).
- Open: verifier (phase 4: re-check plan vs rules, fix missing proposed test after creative edit, fits_deadline), full run, evaluator, usage report/cost, README, packaging.
- Use `.venv/Scripts/python`; use Write/Edit for code containing backslash-n (shell heredocs mangle it).

## Next: Phase 4 (verifier + evaluator + full run)
