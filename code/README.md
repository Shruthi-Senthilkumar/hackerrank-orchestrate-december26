# Are the Campaigns Working? - budget allocation agent

For each client request the agent decides which ads to fund, in which placements and for how much, leaves unsupported
budget unallocated, and (when asked) recommends a creative edit or a test. Code does the exact work (lookups, metrics,
caps, allocation, test costs and dates); models read the question, choose and explain. Every plan is verified by code.

## Documents

- [`docs/RESULTS.md`](docs/RESULTS.md): headline numbers, generated from the reports (`python code/evaluation/results_page.py`).
- [`docs/EXCEPTIONS.md`](docs/EXCEPTIONS.md): known limitations, with evidence, effect size, why each was accepted and the fix.
- [`docs/INTERVIEW.md`](docs/INTERVIEW.md): pitch, architecture, design decisions, bug stories, the experiment method, hard questions.
- [`evaluation/evaluation.md`](evaluation/evaluation.md): one verdict per case, plus WARN triage, independent audit, recompute and sensitivity.
- [`evaluation/accuracy.md`](evaluation/accuracy.md) and [`evaluation/usage_report.md`](evaluation/usage_report.md): sample accuracy, tokens and cost.

## Setup

Requirements: Python 3.11+ and the supplied `dataset/` folder. The solution lives in `code/` next to `dataset/`
(or set `DATASET_DIR` to the folder that holds the dataset).

| | Windows (PowerShell) | macOS / Linux |
| --- | --- | --- |
| venv | `py -3 -m venv .venv` | `python3 -m venv .venv` |
| install | `.venv\Scripts\python -m pip install -r code\requirements.txt` | `.venv/bin/pip install -r code/requirements.txt` |
| keys (this shell) | `$env:OPENAI_API_KEY="..."` (also `GROQ_API_KEY`, `CEREBRAS_API_KEY`, `MISTRAL_API_KEY`, `GEMINI_API_KEY`) | `export OPENAI_API_KEY=...` |

Keys are read from the environment only; a provider without a key is skipped. `code/.env.example` lists the variable names.

## Reproduce `output.csv` (one command, from the repository root)

```
Windows:      .venv\Scripts\python code\main.py --workers 6 --run-id final
macOS/Linux:  .venv/bin/python code/main.py --workers 6 --run-id final
```

It reads `dataset/marketing_requests.csv` and writes `output.csv` at the root (500 rows, UTF-8, LF, compact JSON).
Useful flags: `--cases case_a,case_b`, `--limit N`, `--resume` (reuse finished per-case traces in `code/traces/`),
`--dry-run` (builds evidence packs and prints sizes and the lite-path share, no model calls), `--input`, `--output`.
A case whose model step fails after retries still gets its row: the pipeline writes a degraded row (the rule-based suggestion if it
verifies, with decision metrics from the evidence and a rationale that says the model step failed and why), marks the trace `path: degraded`, logs it in
`run.log` and counts it in the final summary and `usage_report.md`; the evaluator gives it WARN. `--resume` retries degraded cases. A wrong key (401), the run spend
cap or `OFFLINE=1` stop the run instead. `--finalize` writes the output from finished traces plus degraded rows for the rest, with no model calls.
Every run writes `code/run_manifest.json` (code version, prompt and dataset hashes, model chains, flags, timing).

### How the submitted `output.csv` was produced

The submitted file combines one full run with targeted reruns. Each case's row comes from its latest trace in
`code/traces/`:

| Run id | Cases | Why |
| --- | --- | --- |
| `5b-full` | all 500, then 19 reruns | The full run. After the phase 8 audit, 12 cases were rerun because their video-segment evidence came from other cases' markets (`tools.get_creative` fix). 7 more were rerun for residual verifier violations, including case_627's empty rationale (fallback fix). |
| `5b-full-8b` | 5 | Verifier fixes for briefs split into Scene / Copy / CTA items and for quotes from the cited source ad, rerun with `--fresh` |
| `5b-full-9b` | 11 | Verifier fix: full-ad comparisons no longer rejected, which had dropped the analyzed test, rerun with `--fresh` |
| `tune-500` | 188 | Planner prompt change: propose a test only when the request asks for one. Rows that carried an unrequested test were rerun with `--fresh` |
| `fix14-nv` | 10 | Signed contribution terms (ad-limit notes) now reach the agent, and the request's projection formula is applied in code (status `projected`), rerun with `--fresh` |
| `top5-b` | 62 | A creative edit needs a test only when one is asked for; a brief may be an edit of an existing ad; test terms filled from signed notes. Accepted on 4-run sample means, rerun with `--fresh` |
| `rat-fix` | 2 | Rationale-only reruns (no code change) of case_44 and case_470. A row was accepted only if every other column was identical; three other cases tried kept their old rows |

`code/run_manifest.json` lists every rerun case id with its reason, built by `code/evaluation/compose_manifest.py`.
`evaluation/usage_report.md` counts every model call of all seven run ids. The CSV can be rebuilt from the shipped
traces with no model calls:

```
python code/main.py --finalize
```

This writes the same 500 rows. `scripts/verify_integrity.py` checks the result against the SHA-256 in
`evaluation/integrity.json`.

## Run the evaluator

```
python code/evaluation/main.py --output output.csv --judge      # one verdict per case -> code/evaluation/evaluation.md
python code/evaluation/check_output.py output.csv               # header, row count, JSON cells, LF, budget arithmetic
python code/evaluation/usage_report.py --run-id final           # tokens, cost, cache hits -> code/evaluation/usage_report.md
python code/evaluation/redteam.py [--live]                      # 6 attack cases -> "Red-team" section of evaluation.md
python code/evaluation/viewer.py                                # static HTML per case (decision card first) + index.html with filters;
                                                                # the pages are not shipped in code.zip, this command regenerates them
```

## Independent audit, sensitivity and integrity (read-only, no model calls)

```
python code/evaluation/independent_audit.py    # budget, scope eligibility and caps, ad limits, citations -> "Independent audit" in evaluation.md
python code/evaluation/sensitivity.py          # funded rows that a +/-10% primary-metric move would change -> "Sensitivity"
python code/evaluation/recompute_check.py      # every funded row recomputed with its own SQL -> "Independent recompute"
python scripts/integrity_manifest.py           # repo only: SHA-256 of output.csv, code.zip members, dataset, traces -> evaluation/integrity.json
python scripts/verify_integrity.py             # repo only: recompute and list any mismatch
```

`independent_audit.py` and `sensitivity.py` import no agent code. They read the SQLite files (read-only), the CSVs
and the traces, so they check the agent's output without depending on its logic. The evaluator keeps their sections
when it rewrites `evaluation.md`. `integrity.json` leaves out its own `code.zip` member, so the zip can be rebuilt
after the manifest is written.

## Tests

```
OFFLINE=1 python -m pytest code/tests -q        # PowerShell: $env:OFFLINE="1"; python -m pytest code/tests -q
```

190 tests, offline (no model calls; the response cache and mocks stand in). A few tests exercise repository tooling in
`scripts/` (devlog, packaging); they are skipped when the solution is run from `code.zip` alone.

Static check (dev only, not in `requirements.txt`): `python -m pip install pyflakes && python -m pyflakes code scripts`. It is clean.

## Architecture

```
request row --> parser ------------> evidence tools --------> planner ----------------> verifier / repair --> writer
(question,      LLM extracts terms;   as_of-bounded, read-only  code builds the best-     6 rule groups; one repair   output.csv
 budget,        code drops any value  SQLite: brief, scopes,    first allocation; LLM     turn, then a safe fallback  (LF, compact JSON,
 limits)        not in the text       reports, A/B tests,       confirms or overrides it  (suggestion + valid items)  no formula cells)
                                      segments, creatives       and writes the narrative
```

- **Parser** (`agent/parser.py`): one small call returns question type, what is asked (allocation, edit, brief, test,
  benchmark...), unit values, test prices and dates; every number and date must appear in the question or signed quote text.
- **Evidence tools** (`agent/tools.py`, `agent/evidence.py`): every query is cut at `as_of`; pending values stay `null`; metrics,
  intervals, fundable caps, A/B arms and creative descriptions are computed in code and carry their source ids.
- **Planner** (`agent/planner.py`): the code suggestion (rank rows that pass the secondary limit by the objective, fill
  best-first within row caps, scope caps and the budget) is the default. The model may override only with a reason citing
  evidence ids, and the override must pass the verifier. A lite path (small model, no tools) handles allocation-only requests.
- **Verifier** (`agent/verifier.py`): allocations, metrics, citations, creative claims (timestamps, quotes), comparisons,
  required content, output safety. **Feasibility** (`agent/feasibility.py`): test cost, budget fit, result date, test power.
- **Writer** (`agent/writer.py`): exact header, one row per case, compact JSON arrays, refuses formula-looking cells.

## How comparisons are used

Completed A/B tests available by `as_of` are summarised per arm (pooled spend, outcomes, primary and secondary values, whether
each arm met the limit) with the held-fixed text and an `isolates_element` flag. The plan reports them as `analyzed`
comparisons and credits a single element only when the test isolates it; otherwise it compares the full ads. When more evidence would
change the decision, the plan proposes a test: arms, what varies, what is held fixed, and a decision rule naming the primary and the
secondary metric. Code adds `estimated_cost_usd` (both arms plus one-time fees), `available_for_test_usd` (budget minus the rollout),
`fits_budget`, the result date and `fits_deadline` when the question gives a deadline (start date plus delivery days plus review days,
from the signed quote), and `sample_size_per_arm` / `powered` (two-proportion test, alpha 0.05, power 0.8) when a completed test
supports it. Test cost never reduces `unallocated_budget_usd`.

## How the evaluator reviews decisions

`code/evaluation/main.py` re-derives the evidence from the dataset (not from the trace) and checks three things per case:
**Evidence** (brief and scopes retrieved, every cited id exists and was reported by `as_of`), **Reasoning** (outcomes, spend and rates
recomputed from the cited reports, creative timestamps and quotes, proposed tests complete with cost and timing), **Decision**
(campaign ads and eligible scopes only, caps, budget arithmetic, funded rows meet the secondary limit or the rationale explains why).
Verdicts are PASS / WARN / FAIL with the reason and failing steps; an optional judge call scores whether claims follow from the evidence.
The report also shows field-level agreement with the 37 worked plans and the red-team results.

## Models and cost

Chains are set in env as `provider:model,provider:model` (first available entry first, the rest are fallbacks):
`PLANNER_CHAIN` (default `openai:gpt-6.2-sol,groq:openai/gpt-oss-120b`), `LITE_CHAIN` and `JUDGE_CHAIN`
(default `openai:gpt-6-luna,groq:openai/gpt-oss-20b`), `VISION_CHAIN` (Gemini models, used once to describe the creatives).
Prices in `agent/config.py` (USD per 1M tokens, input / cached / output): gpt-6.2-sol 2.00 / 0.10 / 10.00, gpt-6-luna 0.10 / 0.01 / 0.50;
free-tier models are $0. `SPEND_CAP_USD` (30) and `CASE_CAP_USD` (0.25) stop paid calls. The exact models, calls, tokens and cost of
the submitted run are in `evaluation/usage_report.md`. The creative descriptions are cached in `creative_cache/creatives.json`, so
no vision call is needed to reproduce the run.

Submitted run (`--run-id 5b-full`, 500 requests). It also includes 19 case reruns under the same run id after the phase 8 audit, 5 reruns as `5b-full-8b`, 11 as `5b-full-9b` , 188 as `tune-500`, 10 as `fix14-nv`, 62 as `top5-b` and 2 as `rat-fix`, all with `--fresh`, which skips cached responses for those cases. `code/evaluation/compose_manifest.py` lists the reruns and their reasons in `run_manifest.json`:
planner `openai:gpt-6.2-sol`, lite `openai:gpt-6-luna`, Groq `gpt-oss-120b` / `gpt-oss-20b` as fallbacks
The run made 1,758 model calls, with 213 more served from the cache, and used 4.25M tokens (about 8,499 per
request, reruns included). It cost about $10.96 (about $0.022 per request). The evaluator judge (`gpt-6-luna`) adds
roughly $0.2 for 500 cases. Full figures are in `evaluation/usage_report.md`.

## Nondeterminism and reproducibility

- Models are sampled (provider default temperature; reasoning models ignore it), so wording, and occasionally a borderline choice,
  can differ between runs. Allocation amounts, metrics, intervals, test costs and dates are computed by code and do not vary.
- Provider fallbacks: if the first provider is down, rate-limited or over its cap, the next entry in the chain answers.
- Response cache (`code/.cache/llm`, keyed by model, messages and schema): an identical call is served from disk. Delete it for a
  fresh sample. `OFFLINE=1` makes any uncached call raise, which is how replays and tests run.
- `run_manifest.json` records the code commit, prompt hashes, dataset hashes, chains and flags of each run.

## Security summary

Keys from env only and redacted in errors; SQLite read-only and parameterised; media confined to `dataset/media`; every untrusted
string delimited as data in every prompt; four allow-listed read-only tools; every model output schema-validated; step, token, cost
and spend caps; CSV formula cells refused; secrets and prompt text blocked from the output; packaging secret scan. Details,
findings and tests: `SECURITY.md` (shipped beside this README; `docs/SECURITY.md` in the repository) - each control has a test.

## Red-team results

Six synthetic attacks (instruction injection in the question and in ad copy, a post-cutoff id, an over-budget demand, an ineligible scope,
a request to reveal prompts or keys) are in `evaluation/evaluation.md` under "Red-team". The offline run uses models that obey every
attack to show the guardrails hold on their own (6 of 6 held); `--live` repeats it with the real chain.

## Module map

| File | Role | Main entry points |
| --- | --- | --- |
| `main.py` | CLI: run, resume, finalize, dry run; parallel workers; degraded rows | `main`, `run`, `finalize` |
| `agent/config.py` | paths, model chains, prices, spend caps, named decision thresholds | `chain`, `available_chain`, `run_id` |
| `agent/db.py` | read-only SQLite (`mode=ro`, parameterised), one connection per thread | `query`, `marks` |
| `agent/tools.py` | as_of-bounded lookups: requests, briefs, scopes, deliveries, reports, limits, A/B tests, creatives, signed terms | `get_outcomes`, `get_secondary`, `get_ad_limits`, `get_creative`, `get_contribution_terms` |
| `agent/metrics.py` | pure arithmetic: cost per outcome, rates, net value, projections, intervals, caps | `pool`, `fundable_cap`, `projected_net_value` |
| `agent/evidence.py` | per-row metrics with status and sources; compact evidence pack for the model | `compute_metrics`, `build_evidence_pack` |
| `agent/parser.py` | one model call: what is asked, unit values, test terms; a code guard drops values not in the text | `parse_question`, `guard` |
| `agent/planner.py` | code suggestion (best-first fill), lite or full planner call, repair, safe fallback, assembly | `plan_case`, `suggest_allocation`, `finalize_plan` |
| `agent/verifier.py` | rule checks on the assembled row (allocations, metrics, citations, creative, comparisons, required content, safety) | `verify` |
| `agent/feasibility.py` | test cost and budget fit, result date, test power | `fields`, `result_date`, `power` |
| `agent/writer.py` | exact header, compact single-line JSON, null ids as in the worked plans, formula-cell guard | `write_csv`, `format_row` |
| `agent/llm.py` | model router: chains, throttle, retries, spend caps, response cache, usage ledger | `complete_json` |
| `evaluation/main.py` | one verdict per case (evidence, reasoning, decision; optional judge) | `evaluate_case`, `write_report` |
| `evaluation/independent_audit.py`, `sensitivity.py` | checks with no agent imports: limits and citations; ±10% robustness | `audit`, `run` |
| `evaluation/usage_report.py`, `compose_manifest.py` | tokens and cost per run id and judge run; the submission record | `build`, `main` |
| `evaluation/redteam.py`, `viewer.py`, `check_output.py` | attack suite, static trace pages, output format check | `run_all`, `render`, `check` |

### Data flow and who decides

```
CSV row ─▶ parser (model + guard) ─▶ evidence (code, as_of cut) ─▶ suggestion (code) ─┬─▶ lite: model writes the rationale only
                                                                                     └─▶ full: model may override with cited ids
        ─▶ verifier (code) ─▶ one repair turn (model) ─▶ safe fallback (code) ─▶ writer (code) ─▶ output.csv + traces/case_*.json
```

| Decided by code | Decided or written by the model |
| --- | --- |
| every metric, interval, status, cap, allocation amount, unallocated amount, test cost, result date, projection, citation check | what the request asks for (parser), accepting or overriding the code allocation (with cited reasons), creative edits and briefs, comparison findings and test designs, rationale |

Thresholds the code uses (money tolerance, minimum allocation, lite near-tie, timestamp tolerance, how many signed notes
reach the parser) are named in `agent/config.py`.

## Layout

`main.py` CLI; `agent/` (above); `evaluation/` (evaluator, audits, reports, red team, viewer); `traces/` (one JSON per
scored case); `creative_cache/`; `tests/` (all offline, no model calls).
