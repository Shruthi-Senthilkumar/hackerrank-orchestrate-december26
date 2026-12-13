# Token usage and cost

Run id: `5b-full,5b-full-8b,5b-full-9b`. Requests in the run: 500. Source: the usage ledger (`code/.cache/usage.jsonl`), one line per model call; cache hits are listed separately and cost nothing.
Reproducibility record: `code/run_manifest.json` (git commit `9235627f3e`, started 2026-12-13T04:01:49Z, finished 2026-12-13T06:19:41Z, workers 6, chains {'planner': ['openai:gpt-6.2-sol', 'groq:openai/gpt-oss-120b'], 'lite': ['openai:gpt-6-luna', 'groq:openai/gpt-oss-20b'], 'judge': ['openai:gpt-6-luna', 'groq:openai/gpt-oss-20b'], 'vision': ['gemini:gemini-3.8-flash', 'gemini:gemini-3.7-flash', 'gemini:gemini-3.6-flash', 'gemini:gemini-3.5-flash', 'gemini:gemini-3.5-flash-lite', 'gemini:gemini-3.1-flash-lite', 'groq:qwen/qwen3.8-27b']}).
- Rerun under `5b-full`: case_192, case_228, case_236, case_386, case_394, case_397, case_435, case_456, case_536, case_581, case_612, case_627. Reason: phase 8 audit: video-segment evidence came from other cases' deliveries (tools.get_creative fixed to case scopes).
- Rerun under `5b-full`: case_170, case_176, case_283, case_384, case_415, case_528, case_627. Reason: phase 8 audit: residual verifier violations; case_627 also had an empty rationale (safe_fallback fixed).
- Rerun under `5b-full-8b`: case_170, case_176, case_283, case_384, case_528. Reason: phase 8b: response cache bypassed (--fresh) after verifier fixes for split creative briefs and quotes from the cited source ad.
- Rerun under `5b-full-9b`: case_52, case_58, case_107, case_161, case_219, case_355, case_412, case_449, case_457, case_565, case_579. Reason: phase 9: verifier rule cmp.element_not_isolated rejected full-ad comparisons and the fallback dropped the analyzed test; fixed and rerun with --fresh.

## Models used (agent run)

| Provider | Model | Calls | Cache hits | Input tokens | Cached input | Output tokens | Fallback calls | Est. cost (USD) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| groq | openai/gpt-oss-120b | 2 | 0 | 3,346 | 0 | 2,261 | 2 | 0.0000 |
| groq | openai/gpt-oss-20b | 21 | 0 | 19,230 | 4,096 | 4,401 | 21 | 0.0000 |
| openai | gpt-6-luna | 176 | 0 | 139,388 | 0 | 66,951 | 0 | 0.0474 |
| openai | gpt-6.2-sol | 851 | 213 | 1,809,447 | 889,040 | 463,972 | 0 | 6.5695 |
| **Total** | | 1050 | 213 | 1,971,411 | 893,136 | 537,585 | 23 | 6.6169 |

## Totals

- Model calls: 1050 (plus 213 served from the response cache)
- Tokens: input 1,971,411 (of which cached 893,136), output 537,585, total 2,508,996
- Average tokens per request: 5,018 (input 3,943, output 1,075)
- Estimated total cost: $6.6169; per request: $0.01323
- Fallback calls (a later model in the chain answered): 23
- Degraded rows (the model step failed, the row is the rule-based plan): 0
- Free-tier models are priced at $0; priced models use the PRICES table in `code/agent/config.py` (USD per 1M tokens: input, cached input, output; reasoning tokens are billed as output).

## Judge usage

No judge calls in this run.

