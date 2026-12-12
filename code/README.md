# Campaign agent

## Setup

## Run

## Evaluator

## How comparisons are used

## Nondeterminism and cost

## Run commands

Windows: `.venv\Scripts\python code\main.py`
macOS/Linux: `python3 code/main.py`

## Creative descriptions

`scripts/build_creatives.py` describes each catalog image/video once with the vision model and caches the result by
sha256 in `code/creative_cache/creatives.json` (committed, so runs are reproducible and need no vision quota).
Run `.venv\Scripts\python scripts\build_creatives.py` only after the media change.

## Models and cost controls (interim notes; the final README is written after the full run)

- Chains in env, format `provider:model,provider:model`: `PLANNER_CHAIN` (default `openai:gpt-6.2-sol,groq:openai/gpt-oss-120b`),
  `LITE_CHAIN` and `JUDGE_CHAIN` (default `openai:gpt-6-luna,groq:openai/gpt-oss-20b`), `VISION_CHAIN`. Providers: openai, groq,
  cerebras, mistral (all through the openai SDK) and gemini (vision only). A provider without its key (`OPENAI_API_KEY`, `GROQ_API_KEY`,
  `CEREBRAS_API_KEY`, `MISTRAL_API_KEY`, `GEMINI_API_KEY`) is skipped.
- `SPEND_CAP_USD` (default 30) stops paid calls for the run, `CASE_CAP_USD` (default 0.25) per case; every ledger line carries `RUN_ID`.
- `OFFLINE=1` makes any model call that is not served from `code/.cache/llm` raise (replays and tests).
- `--workers N` (default 6) runs cases in parallel; each case writes its trace as soon as it finishes; `--resume` reuses them.
- Evaluator: `python code/evaluation/main.py --output output.csv [--judge]`; output check: `python code/evaluation/check_output.py`;
  usage report: `python code/evaluation/usage_report.py --run-id RUN`.
