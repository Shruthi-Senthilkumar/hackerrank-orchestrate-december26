# Token usage and cost

Run id: `5b-full`. Requests in the run: 500. Source: the usage ledger (`code/.cache/usage.jsonl`), one line per model call; cache hits are listed separately and cost nothing.
Reproducibility record: `code/run_manifest.json` (git commit `cc83ea98ed`, started 2026-12-13T04:01:45Z, finished 2026-12-13T04:19:55Z, workers 6, chains {'planner': ['openai:gpt-6.2-sol', 'groq:openai/gpt-oss-120b'], 'lite': ['openai:gpt-6-luna', 'groq:openai/gpt-oss-20b'], 'judge': ['openai:gpt-6-luna', 'groq:openai/gpt-oss-20b'], 'vision': ['gemini:gemini-3.8-flash', 'gemini:gemini-3.7-flash', 'gemini:gemini-3.6-flash', 'gemini:gemini-3.5-flash', 'gemini:gemini-3.5-flash-lite', 'gemini:gemini-3.1-flash-lite', 'groq:qwen/qwen3.8-27b']}).

## Models used (agent run)

| Provider | Model | Calls | Cache hits | Input tokens | Cached input | Output tokens | Fallback calls | Est. cost (USD) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| groq | openai/gpt-oss-120b | 1 | 0 | 1,657 | 0 | 1,176 | 1 | 0.0000 |
| groq | openai/gpt-oss-20b | 21 | 0 | 19,230 | 4,096 | 4,401 | 21 | 0.0000 |
| openai | gpt-6-luna | 176 | 0 | 139,388 | 0 | 66,951 | 0 | 0.0474 |
| openai | gpt-6.2-sol | 796 | 181 | 1,668,669 | 813,565 | 421,919 | 0 | 6.0108 |
| **Total** | | 994 | 181 | 1,828,944 | 817,661 | 494,447 | 22 | 6.0582 |

## Totals

- Model calls: 994 (plus 181 served from the response cache)
- Tokens: input 1,828,944 (of which cached 817,661), output 494,447, total 2,323,391
- Average tokens per request: 4,647 (input 3,658, output 989)
- Estimated total cost: $6.0582; per request: $0.01212
- Fallback calls (a later model in the chain answered): 22
- Degraded rows (the model step failed, the row is the rule-based plan): 0
- Free-tier models are priced at $0; priced models use the PRICES table in `code/agent/config.py` (USD per 1M tokens: input, cached input, output; reasoning tokens are billed as output).

## Judge usage

No judge calls in this run.

