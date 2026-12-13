# Token usage and cost

Run id: `5b-full,5b-full-8b`. Requests in the run: 500. Source: the usage ledger (`code/.cache/usage.jsonl`), one line per model call; cache hits are listed separately and cost nothing.
Reproducibility record: `code/run_manifest.json` (git commit `d0ced0836a`, started 2026-12-13T04:01:49Z, finished 2026-12-13T06:05:02Z, workers 6, chains {'planner': ['openai:gpt-6.2-sol', 'groq:openai/gpt-oss-120b'], 'lite': ['openai:gpt-6-luna', 'groq:openai/gpt-oss-20b'], 'judge': ['openai:gpt-6-luna', 'groq:openai/gpt-oss-20b'], 'vision': ['gemini:gemini-3.8-flash', 'gemini:gemini-3.7-flash', 'gemini:gemini-3.6-flash', 'gemini:gemini-3.5-flash', 'gemini:gemini-3.5-flash-lite', 'gemini:gemini-3.1-flash-lite', 'groq:qwen/qwen3.8-27b']}).
- Rerun under `5b-full`: case_192, case_228, case_236, case_386, case_394, case_397, case_435, case_456, case_536, case_581, case_612, case_627. Reason: phase 8 audit: video-segment evidence came from other cases' deliveries (tools.get_creative fixed to case scopes).
- Rerun under `5b-full`: case_170, case_176, case_283, case_384, case_415, case_528, case_627. Reason: phase 8 audit: residual verifier violations; case_627 also had an empty rationale (safe_fallback fixed).
- Rerun under `5b-full-8b`: case_170, case_176, case_283, case_384, case_528. Reason: phase 8b: response cache bypassed (--fresh) after verifier fixes for split creative briefs and quotes from the cited source ad.

## Models used (agent run)

| Provider | Model | Calls | Cache hits | Input tokens | Cached input | Output tokens | Fallback calls | Est. cost (USD) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| groq | openai/gpt-oss-120b | 2 | 0 | 3,346 | 0 | 2,261 | 2 | 0.0000 |
| groq | openai/gpt-oss-20b | 21 | 0 | 19,230 | 4,096 | 4,401 | 21 | 0.0000 |
| openai | gpt-6-luna | 176 | 0 | 139,388 | 0 | 66,951 | 0 | 0.0474 |
| openai | gpt-6.2-sol | 828 | 213 | 1,759,383 | 863,737 | 447,638 | 0 | 6.3541 |
| **Total** | | 1027 | 213 | 1,921,347 | 867,833 | 521,251 | 23 | 6.4015 |

## Totals

- Model calls: 1027 (plus 213 served from the response cache)
- Tokens: input 1,921,347 (of which cached 867,833), output 521,251, total 2,442,598
- Average tokens per request: 4,885 (input 3,843, output 1,043)
- Estimated total cost: $6.4015; per request: $0.01280
- Fallback calls (a later model in the chain answered): 23
- Degraded rows (the model step failed, the row is the rule-based plan): 0
- Free-tier models are priced at $0; priced models use the PRICES table in `code/agent/config.py` (USD per 1M tokens: input, cached input, output; reasoning tokens are billed as output).

## Judge usage

No judge calls in this run.

