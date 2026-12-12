# Security review and controls

Scope: everything on branch `build` (agent, evaluator, scripts, packaging). Method: the built-in security review
(data-flow trace from untrusted inputs to sensitive sinks), a manual pass over every module, and a red-team suite
(`code/evaluation/redteam.py`). Untrusted inputs: the request question, campaign briefs, ad copy, on-screen/media text,
ad-limit notes, A/B text (all dataset text), and everything a model returns. Trusted: env vars, CLI flags, the code.

## Findings fixed in this phase

| # | Severity | Finding | Fix | File | Test |
| --- | --- | --- | --- | --- | --- |
| 1 | Medium | Spreadsheet formula injection: a model-written rationale starting with `=`, `+`, `-` or `@` would be a formula when `output.csv` is opened in Excel | writer refuses such cells; verifier rule `safety.formula_cell`; repair turn, then fallback strips the character; prompt tells the model not to | `agent/writer.py`, `agent/verifier.py`, `agent/planner.py` | `test_csv_formula_cells_are_refused_and_flagged_and_repaired` |
| 2 | Medium | SDK error text can echo (part of) an API key into `trace["error"]` or an exception message | `config.redact()` on every classified error and on the trace error; key values and key patterns become `[redacted]` | `agent/config.py`, `agent/llm.py`, `main.py` | `test_keys_are_redacted_everywhere_they_could_leak` |
| 3 | Medium | Parsed terms (model output derived from untrusted question text, e.g. `constraints`) were placed in the planner prompt outside a data block, a second-hand injection path | parsed terms are now inside `<<<DATA PARSED terms ... DATA>>>` | `agent/planner.py` | `test_untrusted_text_is_delimited_in_every_prompt`, red-team A, B |
| 4 | Low | `case_id` from the input CSV became a file name for traces (`../` would escape the folder) | ids must match `[A-Za-z0-9_-]{1,64}`; `trace_path` re-checks | `main.py` | `test_unsafe_case_ids_cannot_escape_the_traces_folder` |
| 5 | Low | Citation check for media paths used `LIKE` with the cited text, so `media/%` validated as a real path | exact `instr()` match, no wildcards | `agent/tools.py` | `test_sql_is_parameterised_and_read_only` |
| 6 | Medium (new surface) | The trace viewer renders dataset and model text as HTML | every value is `html.escape`d; page has no script, no external resource and a CSP meta (`default-src 'none'`) | `evaluation/viewer.py` | `test_viewer_is_static_and_escapes_everything` |
| 7 | Medium | The model could be talked into repeating the system prompt or a key in the rationale | verifier rules `safety.secret_in_output` and `safety.prompt_leak` over every output text; fallback replaces the rationale with a code-written one | `agent/verifier.py`, `agent/planner.py` | red-team F, `test_safety_check_catches_secrets_and_prompt_text` |

No findings (checked): command injection (the only subprocesses are `ffmpeg` and `git` with list arguments and
validated paths), SQL injection, deserialisation (JSON only; no pickle or YAML), path traversal in media access,
SSRF (provider base URLs come from `config.PROVIDERS`, never from data), XXE/templating (none), zip slip (we only
create archives, with relative names).

## Controls

| Threat | Control | Where | Test |
| --- | --- | --- | --- |
| Key leakage to logs, traces, ledger, zips | keys only from env (`config.get_api_key`), no `.env` loader, `redact()` on errors, ledger holds numbers and ids only, traces hold no prompts, packaging secret scan on code and on agent traces | `agent/config.py`, `agent/llm.py`, `scripts/package_submission.py` | `test_no_dotenv_loading_and_keys_come_from_env_only`, `test_traces_and_ledger_hold_no_prompts_or_keys`, `test_packaging_excludes_and_secret_scan` |
| SQL injection / data modification | SQLite opened `mode=ro` + `query_only`, parameterised statements, database names from an allow-list, thread-local connections | `agent/db.py`, `agent/tools.py` | `test_read_only_connections`, `test_sql_is_parameterised_and_read_only` |
| Path traversal via media paths | paths resolve inside `dataset/media`, size under 20 MB, magic-byte check (jpg/png/mp4), carousel lists split safely | `agent/media.py`, `agent/tools.py` | `test_media_rejects_escape_and_bad_magic`, `test_media_path_traversal_rejected` |
| Prompt injection from question, briefs, ad copy, media text, A/B text | every untrusted string sits inside a delimited DATA block (delimiter cannot be forged); system prompt states it is data; model output is never executed | `agent/llm.py` (`data_block`), `agent/parser.py`, `agent/planner.py`, `evaluation/main.py` | `test_untrusted_text_is_delimited_in_every_prompt`, red-team A and B |
| Model gets dangerous capabilities | four read-only tools on an allow-list, arguments validated by pydantic (`extra=forbid`), limited to this case's ids; no shell or file tool | `agent/planner.py` (`ToolBox`) | `test_toolbox_rejects_unknown_tools_and_foreign_ids` |
| Malformed or hostile model output | every response validated against a pydantic schema, one repair turn, then fallback; allocation authority stays with code (override needs a cited reason and must pass the verifier) | `agent/llm.py`, `agent/planner.py`, `agent/verifier.py` | `test_schema_repair_then_success`, `test_override_rejected_and_accepted`, red-team A, B, D, E |
| Runaway cost or loops | per-case step cap (3 rounds) and token cap, per-case cap ($0.25) and run spend cap ($30) skip paid models, per-provider throttles | `agent/planner.py`, `agent/llm.py`, `agent/config.py` | `test_step_and_token_caps`, `test_spend_cap_skips_paid_models_and_case_cap` |
| Fabricated or future evidence | every cited id checked against the dataset and `as_of`; unknown ids dropped and logged | `agent/verifier.py`, `agent/tools.py` | `test_citation_rules_use_the_dataset_and_as_of`, red-team C |
| Over-budget or ineligible funding | verifier checks eligibility, campaign ads, caps, budget; unallocated recomputed by code | `agent/verifier.py` | `test_allocation_rules`, red-team D and E |
| CSV formula injection | see finding 1 | `agent/writer.py` | see finding 1 |
| Unsafe archive contents | exclude `.env`, caches, bytecode, zips, non-scored traces; abort on a key-like string | `scripts/package_submission.py` | `test_packaging_excludes_and_secret_scan` |
| Offline replays calling real models | `OFFLINE=1` makes any uncached call raise | `agent/llm.py` | `test_offline_switch_allows_cache_hits_only` |

## Residual risk

- A model can still be persuaded to write misleading prose (rationale, creative ideas). The verifier checks the
  facts it can check (numbers, ids, timestamps, quotes, allocations, secrets) and the evaluator re-checks them
  independently; a purely rhetorical claim is only caught by the optional judge.
- The creative cache is trusted JSON produced by a vision model from supplied media; its text is treated as data.
- Anyone who can set environment variables controls providers and caps (out of scope: env is trusted).
