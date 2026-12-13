# Token usage and cost

Run id: `5b-full,5b-full-8b,5b-full-9b,tune-500,fix14-nv,top5-b,rat-fix`. Requests in the run: 500. Source: the usage ledger (`code/.cache/usage.jsonl`), one line per model call; cache hits are listed separately and cost nothing.
Reproducibility record: `code/run_manifest.json` (git commit `bb4edce445`, started 2026-12-13T04:01:49Z, finished 2026-12-13T09:52:50Z, workers 6, chains {'planner': ['openai:gpt-6.2-sol', 'groq:openai/gpt-oss-120b'], 'lite': ['openai:gpt-6-luna', 'groq:openai/gpt-oss-20b'], 'judge': ['openai:gpt-6-luna', 'groq:openai/gpt-oss-20b'], 'vision': ['gemini:gemini-3.8-flash', 'gemini:gemini-3.7-flash', 'gemini:gemini-3.6-flash', 'gemini:gemini-3.5-flash', 'gemini:gemini-3.5-flash-lite', 'gemini:gemini-3.1-flash-lite', 'groq:qwen/qwen3.8-27b']}).
- Rerun under `5b-full`: case_192, case_228, case_236, case_386, case_394, case_397, case_435, case_456, case_536, case_581, case_612, case_627. Reason: phase 8 audit: video-segment evidence came from other cases' deliveries (tools.get_creative fixed to case scopes).
- Rerun under `5b-full`: case_170, case_176, case_283, case_384, case_415, case_528, case_627. Reason: phase 8 audit: residual verifier violations; case_627 also had an empty rationale (safe_fallback fixed).
- Rerun under `5b-full-8b`: case_170, case_176, case_283, case_384, case_528. Reason: phase 8b: response cache bypassed (--fresh) after verifier fixes for split creative briefs and quotes from the cited source ad.
- Rerun under `5b-full-9b`: case_52, case_58, case_107, case_161, case_219, case_355, case_412, case_449, case_457, case_565, case_579. Reason: phase 9: verifier rule cmp.element_not_isolated rejected full-ad comparisons and the fallback dropped the analyzed test; fixed and rerun with --fresh.
- Rerun under `tune-500`: case_41, case_43, case_46, case_47, case_48, case_57, case_59, case_64, case_65, case_67, case_68, case_70, case_72, case_73, case_74, case_75, case_77, case_80, case_81, case_85, case_87, case_89, case_99, case_101, case_102, case_103, case_106, case_112, case_114, case_118, case_123, case_128, case_129, case_131, case_132, case_133, case_134, case_135, case_139, case_140, case_142, case_145, case_149, case_152, case_155, case_160, case_162, case_166, case_170, case_171, case_176, case_177, case_184, case_188, case_189, case_190, case_193, case_196, case_198, case_200, case_202, case_217, case_222, case_225, case_227, case_229, case_237, case_238, case_240, case_244, case_245, case_250, case_251, case_253, case_254, case_267, case_273, case_274, case_275, case_276, case_277, case_282, case_283, case_285, case_287, case_288, case_294, case_298, case_300, case_302, case_303, case_304, case_306, case_311, case_314, case_315, case_317, case_318, case_325, case_326, case_327, case_329, case_331, case_336, case_337, case_346, case_347, case_348, case_350, case_354, case_359, case_364, case_371, case_377, case_378, case_384, case_390, case_393, case_399, case_407, case_411, case_413, case_415, case_421, case_422, case_424, case_425, case_427, case_437, case_438, case_448, case_451, case_458, case_469, case_470, case_471, case_474, case_479, case_483, case_485, case_486, case_487, case_494, case_498, case_501, case_502, case_503, case_513, case_516, case_517, case_522, case_528, case_531, case_534, case_535, case_539, case_545, case_550, case_555, case_559, case_561, case_568, case_570, case_572, case_573, case_581, case_582, case_587, case_597, case_599, case_601, case_604, case_606, case_607, case_609, case_610, case_613, case_614, case_619, case_621, case_625, case_632, case_635, case_638, case_640, case_641, case_642, case_643. Reason: phase 10: planner prompt now proposes a test only when the request asks for one; the 188 cases whose row carried an unrequested test were rerun with --fresh.
- Rerun under `fix14-nv`: case_59, case_145, case_245, case_282, case_291, case_343, case_346, case_470, case_518, case_626. Reason: phase 14: signed contribution terms in ad-limit notes now reach the agent and the request's projection formula is applied in code (status projected); rerun with --fresh.
- Rerun under `top5-b`: case_64, case_68, case_72, case_75, case_85, case_89, case_101, case_103, case_106, case_128, case_131, case_132, case_138, case_160, case_162, case_170, case_171, case_176, case_188, case_190, case_193, case_229, case_237, case_251, case_260, case_267, case_275, case_276, case_283, case_300, case_303, case_304, case_326, case_331, case_359, case_366, case_371, case_377, case_384, case_399, case_407, case_426, case_433, case_451, case_458, case_459, case_471, case_474, case_479, case_494, case_513, case_516, case_528, case_561, case_570, case_572, case_581, case_599, case_601, case_610, case_614, case_625. Reason: phase 16: a creative edit needs a test only when one is asked for, a brief may be written as an edit of an existing ad, and test terms are filled from signed notes; accepted on 4-run sample means; rerun with --fresh.
- Rerun under `rat-fix`: case_44, case_470. Reason: rationale-only rerun with --fresh (no code change): a new row was accepted only if every column except the rationale was identical; case_638, case_246 and case_305 were tried 3 times each and kept their old rows.

## Models used (agent run)

| Provider | Model | Calls | Cache hits | Input tokens | Cached input | Output tokens | Fallback calls | Est. cost (USD) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| groq | openai/gpt-oss-120b | 3 | 0 | 4,882 | 0 | 3,098 | 3 | 0.0000 |
| groq | openai/gpt-oss-20b | 22 | 0 | 20,007 | 4,608 | 4,632 | 22 | 0.0000 |
| openai | gpt-6-luna | 198 | 0 | 156,270 | 0 | 75,182 | 0 | 0.0532 |
| openai | gpt-6.2-sol | 1535 | 213 | 3,222,372 | 1,665,361 | 763,050 | 0 | 10.9110 |
| **Total** | | 1758 | 213 | 3,403,531 | 1,669,969 | 845,962 | 25 | 10.9642 |

## Totals

- Model calls: 1758 (plus 213 served from the response cache)
- Tokens: input 3,403,531 (of which cached 1,669,969), output 845,962, total 4,249,493
- Average tokens per request: 8,499 (input 6,807, output 1,692)
- Estimated total cost: $10.9642; per request: $0.02193
- Fallback calls (a later model in the chain answered): 25
- Degraded rows (the model step failed, the row is the rule-based plan): 0
- Free-tier models are priced at $0; priced models use the PRICES table in `code/agent/config.py` (USD per 1M tokens: input, cached input, output; reasoning tokens are billed as output).

## Judge usage

No judge calls were made under the agent run id(s) above. The evaluator's judge runs have their own run ids, listed in the next section.

## Evaluator judge runs (whole ledger)

The evaluator's judge (`python code/evaluation/main.py --judge`) runs under its own run id. Each run re-scores every case; repeated prompts are served from the response cache at no cost. The last row is the run behind the current `evaluation.md`. Judge cost is not part of the agent totals above.

| Judge run id | Calls | Cache hits | Cost (USD) | Started (UTC) |
| --- | --- | --- | --- | --- |
| `20261213-092246` | 58 | 0 | 0.0063 | 2026-12-13T03:52:50Z |
| `20261213-092556` | 39 | 25 | 0.0055 | 2026-12-13T03:56:00Z |
| `20261213-092920` | 33 | 5 | 0.0088 | 2026-12-13T03:59:30Z |
| `20261213-095011` | 501 | 0 | 0.1174 | 2026-12-13T04:20:16Z |
| `20261213-101924` | 1 | 499 | 0.0004 | 2026-12-13T04:49:25Z |
| `20261213-102449` | 6 | 0 | 0.0014 | 2026-12-13T04:54:54Z |
| `20261213-102522` | 6 | 0 | 0.0021 | 2026-12-13T04:55:29Z |
| `20261213-102624` | 514 | 0 | 0.1659 | 2026-12-13T04:56:29Z |
| `20261213-111947` | 32 | 473 | 0.0134 | 2026-12-13T05:49:48Z |
| `20261213-113626` | 11 | 491 | 0.0041 | 2026-12-13T06:06:26Z |
| `20261213-115007` | 14 | 487 | 0.0060 | 2026-12-13T06:20:07Z |
| `20261213-121633` | 196 | 311 | 0.0656 | 2026-12-13T06:46:34Z |
| `20261213-123342` | 9 | 493 | 0.0035 | 2026-12-13T07:03:42Z |
| `20261213-125030` | 2 | 498 | 0.0010 | 2026-12-13T07:20:30Z |
| `20261213-140125` | 31 | 470 | 0.0098 | 2026-12-13T08:31:25Z |
| `20261213-140416` | 2 | 0 | 0.0004 | 2026-12-13T08:34:21Z |
| `20261213-140546` | 11 | 489 | 0.0027 | 2026-12-13T08:35:46Z |
| `20261213-144351` | 63 | 438 | 0.0208 | 2026-12-13T09:13:52Z |
| `20261213-144929` | 1 | 500 | 0.0006 | 2026-12-13T09:19:29Z |
| **all** | 1530 | 5179 | 0.4357 | |
