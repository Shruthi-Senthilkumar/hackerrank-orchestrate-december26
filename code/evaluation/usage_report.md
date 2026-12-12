# Token usage and cost

Run id: `legacy`. Requests in the run: 8. Source: the usage ledger (`code/.cache/usage.jsonl`), one line per model call; cache hits are listed separately and cost nothing.
Reproducibility record: `code/run_manifest.json` (no manifest was written for run id `legacy`).

## Models used (agent run)

| Provider | Model | Calls | Cache hits | Input tokens | Cached input | Output tokens | Fallback calls | Est. cost (USD) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| gemini | gemini-3.1-flash-lite | 1 | 0 | 712 | 0 | 400 | 1 | 0.0000 |
| gemini | gemini-3.5-flash | 1 | 0 | 1,248 | 0 | 1,021 | 1 | 0.0000 |
| gemini | gemini-3.5-flash-lite | 35 | 0 | 54,291 | 0 | 16,602 | 35 | 0.0000 |
| gemini | gemini-3.6-flash | 22 | 0 | 35,671 | 0 | 32,059 | 22 | 0.0000 |
| gemini | gemini-3.8-flash | 11 | 0 | 16,039 | 0 | 10,559 | 0 | 0.0000 |
| groq | openai/gpt-oss-120b | 88 | 60 | 176,923 | 0 | 42,106 | 0 | 0.0000 |
| groq | openai/gpt-oss-20b | 6 | 1 | 8,458 | 0 | 1,914 | 4 | 0.0000 |
| groq | qwen/qwen3.8-27b | 26 | 0 | 70,648 | 0 | 9,950 | 26 | 0.0000 |
| **Total** | | 190 | 61 | 363,990 | 0 | 114,611 | 89 | 0.0000 |

## Totals

- Model calls: 190 (plus 61 served from the response cache)
- Tokens: input 363,990 (of which cached 0), output 114,611, total 478,601
- Average tokens per request: 59,825 (input 45,499, output 14,326)
- Estimated total cost: $0.0000; per request: $0.00000
- Fallback calls (a later model in the chain answered): 89
- Free-tier models are priced at $0; priced models use the PRICES table in `code/agent/config.py` (USD per 1M tokens: input, cached input, output; reasoning tokens are billed as output).

## Judge usage

No judge calls in this run.

