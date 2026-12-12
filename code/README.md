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
