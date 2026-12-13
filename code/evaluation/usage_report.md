# Token usage and cost

Run id: `5b-full`. Requests in the run: 500. Source: the usage ledger (`code/.cache/usage.jsonl`), one line per model call; cache hits are listed separately and cost nothing.
Reproducibility record: `code/run_manifest.json` (git commit `cacd8e5b7a`, started 2026-12-13T05:49:09Z, finished 2026-12-13T05:49:23Z, workers 6, chains {'planner': ['openai:gpt-6.2-sol', 'groq:openai/gpt-oss-120b'], 'lite': ['openai:gpt-6-luna', 'groq:openai/gpt-oss-20b'], 'judge': ['openai:gpt-6-luna', 'groq:openai/gpt-oss-20b'], 'vision': ['gemini:gemini-3.8-flash', 'gemini:gemini-3.7-flash', 'gemini:gemini-3.6-flash', 'gemini:gemini-3.5-flash', 'gemini:gemini-3.5-flash-lite', 'gemini:gemini-3.1-flash-lite', 'groq:qwen/qwen3.8-27b']}).

## Models used (agent run)

| Provider | Model | Calls | Cache hits | Input tokens | Cached input | Output tokens | Fallback calls | Est. cost (USD) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| groq | openai/gpt-oss-120b | 2 | 0 | 3,346 | 0 | 2,261 | 2 | 0.0000 |
| groq | openai/gpt-oss-20b | 21 | 0 | 19,230 | 4,096 | 4,401 | 21 | 0.0000 |
| openai | gpt-6-luna | 176 | 0 | 139,388 | 0 | 66,951 | 0 | 0.0474 |
| openai | gpt-6.2-sol | 816 | 213 | 1,733,302 | 851,820 | 440,311 | 0 | 6.2513 |
| **Total** | | 1015 | 213 | 1,895,266 | 855,916 | 513,924 | 23 | 6.2987 |

## Totals

- Model calls: 1015 (plus 213 served from the response cache)
- Tokens: input 1,895,266 (of which cached 855,916), output 513,924, total 2,409,190
- Average tokens per request: 4,818 (input 3,791, output 1,028)
- Estimated total cost: $6.2987; per request: $0.01260
- Fallback calls (a later model in the chain answered): 23
- Degraded rows (the model step failed, the row is the rule-based plan): 0
- Free-tier models are priced at $0; priced models use the PRICES table in `code/agent/config.py` (USD per 1M tokens: input, cached input, output; reasoning tokens are billed as output).

## Judge usage

No judge calls in this run.

