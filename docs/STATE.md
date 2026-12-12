# STATE

## Phases 0-4 done (setup, data layer, LLM client/creatives, agent core, verifier + repair + lite path)
- Phase 4 added: verifier.py (6 rule groups, typed violations), feasibility.py (cost, budget fit, result date from signed quote terms), allocation authority (code suggestion unless a cited, verified override), repair turn then safe fallback, citation auto-clean, parser re-ask + consistency checks, lite path (LITE_MODEL slim call), config-only model names.
- 8 sample cases (gpt-oss-120b): allocations 8/8 exact, unallocated 8/8, metrics exact (rounding fixed to Python round), comparison statuses 8/8; violations before repair 13 -> after 4 -> final 0; repair turns 5, fallbacks 1.
- Tokens: about 6K per case on the full path (parse ~1.6K + plan ~3.4K + repair ~1.6K on ~60% of cases); lite path ~2.5K. 500 cases ~3M tokens full path.
- Lite share (dry run, no model): 316/500 pass the code-side checks; ~92/500 under a pessimistic keyword proxy for asks_for. Real share depends on the parser.
- Quotas: Groq 8K tokens/min and ~200K tokens/day per model (qwen spent earlier; gpt-oss separate); Gemini free 20 requests/day per model. Full run needs paid tier or several days.
- Tests: 47 pass (mocked models only). No case IDs or model names in agent code (test enforces).
- Open: full 500-case run, evaluator (code/evaluation), usage report and cost, README, packaging, scored traces. Parser asks_for is weak at times (sometimes empty); verifier + template fallback cover missing tests.
- Use `.venv/Scripts/python`; use Write/Edit for code containing backslash-n.

## Next: Phase 5 (full run, evaluator, usage report, README, packaging)
