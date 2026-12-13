import csv
import json
import sys
import threading
from argparse import Namespace
from pathlib import Path

import pytest

from agent import config, evidence, llm, manifest, parser, planner, tools, writer
from evaluation import check_output, usage_report
from evaluation import main as evaluator

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
try:
    import package_submission as pkg  # noqa: E402
except ImportError:          # a code.zip checkout has no scripts/
    pkg = None
NEEDS_SCRIPTS = pytest.mark.skipif(not (Path(__file__).resolve().parents[2] / "scripts").is_dir(), reason="repo scripts/ are not shipped in code.zip")
import main as cli  # noqa: E402,F401  (code/main.py)


class Out(llm.BaseModel):
    ok: bool


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(config, "USAGE_LEDGER", tmp_path / "usage.jsonl")
    monkeypatch.setattr(config, "LLM_CACHE_DIR", tmp_path / "llm")
    monkeypatch.setattr(config, "MAX_RETRIES", 1)
    monkeypatch.setenv("RUN_ID", "run-test")
    monkeypatch.setattr(manifest, "MANIFEST", tmp_path / "run_manifest.json")      # tests never write into code/
    monkeypatch.delenv("OFFLINE", raising=False)
    for k in ("OPENAI_API_KEY", "GROQ_API_KEY", "CEREBRAS_API_KEY", "MISTRAL_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    for prov in ("OPENAI", "GROQ", "CEREBRAS", "MISTRAL", "GEMINI"):      # throttles must never block a unit test
        monkeypatch.setenv(f"RPM_{prov}", "100000")
        monkeypatch.setenv(f"TPM_{prov}", "100000000")
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    llm._THROTTLES.clear()
    llm.SPEND.reset()
    return tmp_path


def ledger(tmp):
    return [json.loads(x) for x in (tmp / "usage.jsonl").read_text(encoding="utf-8").splitlines()]


def fake_chat(calls, text='{"ok": true}', tin=1000, tout=500, cached=200):
    def fake(provider, model, messages, js, max_tokens, json_mode=False):
        calls.append((provider, model))
        return text, tin, tout, cached
    return fake


# ---- router / providers --------------------------------------------------------------------------------

def test_chain_parsing_and_provider_skip(env, monkeypatch):
    assert config.parse_chain("openai:gpt-x, groq:openai/gpt-oss-120b") == [("openai", "gpt-x"), ("groq", "openai/gpt-oss-120b")]
    with pytest.raises(ValueError):
        config.parse_chain("nosuch:model")
    with pytest.raises(ValueError):
        config.parse_chain("openai")
    monkeypatch.setenv("PLANNER_CHAIN", "openai:a,cerebras:b,groq:c")
    monkeypatch.setenv("GROQ_API_KEY", "k")
    assert config.available_chain("planner") == [("groq", "c")]       # providers without a key are skipped
    calls = []
    monkeypatch.setattr(llm, "_chat_call", fake_chat(calls))
    assert llm.complete_json("t", [{"role": "user", "content": "x"}], Out).ok
    assert calls == [("groq", "c")]
    monkeypatch.delenv("GROQ_API_KEY")
    with pytest.raises(llm.LLMError, match="no provider with a key"):
        llm.complete_json("t", [{"role": "user", "content": "y"}], Out)


def test_default_chains_are_the_documented_ones():
    assert config.CHAIN_DEFAULTS["planner"] == "openai:gpt-6.2-sol,groq:openai/gpt-oss-120b"
    assert config.CHAIN_DEFAULTS["lite"] == config.CHAIN_DEFAULTS["judge"] == "openai:gpt-6-luna,groq:openai/gpt-oss-20b"


def test_openai_structured_output_schema_is_strict_or_none():
    s = llm.strict_schema(planner.LitePlan.model_json_schema())
    assert s and s["additionalProperties"] is False and set(s["required"]) == set(s["properties"])
    assert llm.strict_schema(planner.PlannerTurn.model_json_schema()) is None     # free-form tool args: not strict-able


# ---- cost, spend cap, run id ---------------------------------------------------------------------------------

def test_call_cost_and_ledger_fields(env, monkeypatch):
    assert config.call_cost("gpt-6.2-sol", 1000, 200, 500) == pytest.approx((800 * 2.0 + 200 * 0.10 + 500 * 10.0) / 1e6)
    assert config.call_cost("gpt-6-luna", 1000, 0, 1000) == pytest.approx((1000 * 0.10 + 1000 * 0.50) / 1e6)
    assert config.call_cost("openai/gpt-oss-120b", 5000, 0, 5000) == 0.0
    monkeypatch.setenv("PLANNER_CHAIN", "openai:gpt-6.2-sol")
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    calls = []
    monkeypatch.setattr(llm, "_chat_call", fake_chat(calls))
    llm.complete_json("t", [{"role": "user", "content": "x"}], Out, case_id="case_x")
    row = ledger(env)[-1]
    assert row["run_id"] == "run-test" and row["cached_tokens"] == 200 and row["cost_usd"] == pytest.approx(0.00662)


def test_spend_cap_skips_paid_models_and_case_cap(env, monkeypatch):
    monkeypatch.setenv("PLANNER_CHAIN", "openai:gpt-6.2-sol,groq:free-model")
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    monkeypatch.setenv("GROQ_API_KEY", "k")
    calls = []
    monkeypatch.setattr(llm, "_chat_call", fake_chat(calls))
    monkeypatch.setattr(config, "SPEND_CAP_USD", 0.001)       # a paid call would be estimated above this
    assert llm.complete_json("t", [{"role": "user", "content": "x"}], Out, case_id="c1").ok
    assert calls == [("groq", "free-model")]
    monkeypatch.setattr(config, "SPEND_CAP_USD", 30.0)
    monkeypatch.setattr(config, "CASE_CAP_USD", 0.0001)
    calls.clear()
    llm.complete_json("t", [{"role": "user", "content": "z"}], Out, case_id="c2")
    assert calls == [("groq", "free-model")]
    monkeypatch.setattr(config, "CASE_CAP_USD", 0.25)
    calls.clear()
    llm.complete_json("t", [{"role": "user", "content": "w"}], Out, case_id="c3")
    assert calls == [("openai", "gpt-6.2-sol")]


def test_spend_resumes_from_the_ledger_of_the_same_run(env, monkeypatch):
    (env / "usage.jsonl").write_text(json.dumps({"run_id": "run-test", "case_id": "a", "cost_usd": 29.995}) + "\n"
                                     + json.dumps({"run_id": "other", "case_id": "a", "cost_usd": 100}) + "\n",
                                     encoding="utf-8")
    assert llm.SPEND.allowed("b", 0.001) is True
    assert llm.SPEND.allowed("b", 0.01) is False        # 29.995 + 0.01 > 30
    llm.SPEND.add("b", 0.002)
    assert llm.SPEND.total == pytest.approx(29.997)


def test_offline_switch_allows_cache_hits_only(env, monkeypatch):
    monkeypatch.setenv("PLANNER_CHAIN", "groq:m")
    monkeypatch.setenv("GROQ_API_KEY", "k")
    calls = []
    monkeypatch.setattr(llm, "_chat_call", fake_chat(calls))
    msgs = [{"role": "user", "content": "same"}]
    llm.complete_json("t", msgs, Out)
    monkeypatch.undo()                                       # drop the fake: the real _chat_call must refuse
    monkeypatch.setattr(config, "CACHE_DIR", env)
    monkeypatch.setattr(config, "USAGE_LEDGER", env / "usage.jsonl")
    monkeypatch.setattr(config, "LLM_CACHE_DIR", env / "llm")
    monkeypatch.setenv("PLANNER_CHAIN", "groq:m")
    monkeypatch.setenv("GROQ_API_KEY", "k")
    monkeypatch.setenv("OFFLINE", "1")
    assert llm.complete_json("t", msgs, Out).ok                     # served from the cache
    with pytest.raises(llm.OfflineError):
        llm.complete_json("t", [{"role": "user", "content": "different"}], Out)


def test_ledger_and_cache_are_thread_safe(env, monkeypatch):
    monkeypatch.setenv("PLANNER_CHAIN", "groq:m")
    monkeypatch.setenv("GROQ_API_KEY", "k")
    monkeypatch.setattr(llm, "_chat_call", fake_chat([], cached=0))
    errs = []

    def work(i):
        try:
            for j in range(5):
                llm.complete_json("t", [{"role": "user", "content": f"{i}-{j}"}], Out, case_id=f"c{i}")
        except Exception as e:  # noqa: BLE001
            errs.append(e)

    threads = [threading.Thread(target=work, args=(i,)) for i in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errs
    assert len(ledger(env)) == 40 and all(r["run_id"] == "run-test" for r in ledger(env))
    assert len(list((env / "llm").glob("*.json"))) == 40


# ---- workers and checkpointing --------------------------------------------------------------------------------

def _row(cid, budget):
    return {"case_id": cid, "allocations_json": [], "unallocated_budget_usd": budget, "decision_metrics_json": [],
            "creative_recommendations_json": [], "comparisons_json": [], "evidence_refs_json": [], "rationale": "r"}


def test_workers_checkpoint_order_and_failures(env, monkeypatch, tmp_path):
    monkeypatch.setattr(config, "TRACES_DIR", tmp_path / "traces")
    ids = ["case_01", "case_02", "case_03", "case_04", "case_05", "case_06", "case_07", "case_08"]

    def fake_plan(cid, trace):
        if cid == "case_03":
            raise llm.LLMError("boom")
        trace.update(path="full", tokens={"input": 10, "output": 5, "cost_usd": 0.01}, violations_initial=[],
                     violations_after_repair=[], violations_final=[], repair_used=False, fallback_used=False)
        row = _row(cid, tools.get_request(cid)["budget_usd"])
        trace["final_row"] = row
        return row

    monkeypatch.setattr(planner, "plan_case", fake_plan)
    out = tmp_path / "o.csv"
    args = Namespace(input=str(config.DATASET / "sample_marketing_requests.csv"), output=str(out), cases=",".join(ids),
                     limit=None, resume=False, dry_run=False, workers=4, run_id=None)
    assert cli.run(ids, args) == 0                                          # complete output: the failure became a degraded row
    with open(out, encoding="utf-8", newline="") as f:
        written = [r["case_id"] for r in csv.DictReader(f)]
    assert written == ids                                                   # input order, one row per case
    progress = json.loads((env / "progress_run-test.json").read_text(encoding="utf-8"))
    assert progress["failed"] == [] and progress["degraded"] == ["case_03"]
    assert len(list((tmp_path / "traces").glob("*.json"))) == 8
    t3 = json.loads((tmp_path / "traces" / "case_03.json").read_text(encoding="utf-8"))
    assert "error" in t3 and t3["path"] == "degraded"
    # resume reuses good traces and a failed retry never overwrites a good checkpoint
    calls = []

    def fail_all(cid, trace):
        calls.append(cid)
        raise llm.LLMError("again")

    monkeypatch.setattr(planner, "plan_case", fail_all)
    args.resume = True
    cli.run(ids, args)
    assert calls == ["case_03"]
    good = json.loads((tmp_path / "traces" / "case_01.json").read_text(encoding="utf-8"))
    assert "final_row" in good


# ---- check_output ------------------------------------------------------------------------------------------------

def test_check_output_catches_each_problem(tmp_path):
    reqs = config.DATASET / "sample_marketing_requests.csv"
    budget = tools.get_request("case_01")["budget_usd"]
    good = _row("case_01", budget)
    path = tmp_path / "o.csv"
    writer.write_csv(path, [good])
    problems, n = check_output.check(path, reqs, partial=True)
    assert problems == [] and n == 1
    assert check_output.check(path, reqs, partial=False)[0]                  # 1 row != 37 requests
    bad = dict(good, unallocated_budget_usd=budget - 1)
    writer.write_csv(path, [bad])
    assert any("unallocated" in p for p in check_output.check(path, reqs, True)[0])
    text = path.read_text(encoding="utf-8")
    path.write_bytes(text.replace("\n", "\r\n").encode("utf-8"))
    assert any("CR" in p for p in check_output.check(path, reqs, True)[0])
    writer.write_csv(path, [good, good])
    assert any("duplicate" in p for p in check_output.check(path, reqs, True)[0])
    writer.write_csv(path, [_row("case_9999", 1)])
    assert any("not in the input" in p for p in check_output.check(path, reqs, True)[0])
    path.write_text(path.read_text(encoding="utf-8").replace("case_9999", "case_01").replace(
        ",[],1,", ",[1],1,"), encoding="utf-8")
    assert any("array of objects" in p for p in check_output.check(path, reqs, True)[0])
    path.write_text("wrong,header\n", encoding="utf-8")
    assert any("header" in p for p in check_output.check(path, reqs, True)[0])
    writer.write_csv(path, [good])
    with open(path, encoding="utf-8", newline="") as f:
        table = list(csv.reader(f))
    table[1][5] = '[{"status": "proposed", "arms": ["a"]}]'          # valid JSON but not compact
    with open(path, "w", encoding="utf-8", newline="") as f:
        csv.writer(f, lineterminator=chr(10)).writerows(table)
    assert any("compact" in p for p in check_output.check(path, reqs, True)[0])


# ---- evaluator verdicts ----------------------------------------------------------------------------------------------

def _eval_fixture():
    cid = "case_01"
    req = tools.get_request(cid)
    pack = evidence.build_evidence_pack(cid, sections=())
    sug = planner.suggest_allocation(req, pack)
    parsed = parser.ParsedQuestion(asks_for=["allocation"], question_type="allocation")
    ctx = planner.build_ctx(req, parsed, pack, sug)
    plan = planner.Plan(allocations=sug, rationale=f"Goal met within the ${int(req['budget_usd'])} budget and the secondary limit.")
    row = planner.assemble(ctx, plan, sug, [])
    trace = {"evidence_ids": sorted(evidence.known_source_ids(pack)), "parsed": parsed.model_dump(), "pack_sections": [],
             "notes": []}
    return req, row, trace


def _status(steps, name):
    return next(s.status for s in steps if s.name == name)


def test_evaluator_passes_a_clean_plan_and_fails_tampering():
    req, row, trace = _eval_fixture()
    steps = evaluator.evaluate_case(req, row, trace)
    assert evaluator.verdict(steps)[0] == "PASS", [(s.name, s.detail) for s in steps if s.status != "ok"]
    # no trace -> cannot confirm retrieval -> WARN, not PASS
    assert evaluator.verdict(evaluator.evaluate_case(req, row, None))[0] == "WARN"
    # a fabricated citation fails evidence
    bad = json.loads(json.dumps(row))
    bad["evidence_refs_json"].append({"source_id": "outcome-report_999999", "detail": "x"})
    assert _status(evaluator.evaluate_case(req, bad, trace), "citations_exist_by_as_of") == "fail"
    # a citation reported after as_of fails evidence
    future = json.loads(json.dumps(row))
    future["evidence_refs_json"].append({"source_id": "delivery_722", "detail": "x"})
    assert _status(evaluator.evaluate_case(req, future, trace), "citations_exist_by_as_of") == "fail"
    # edited metrics fail the recomputation from cited records
    tampered = json.loads(json.dumps(row))
    tampered["decision_metrics_json"][0]["qualifying_outcomes"] = 999
    steps = evaluator.evaluate_case(req, tampered, trace)
    assert _status(steps, "metrics_match_evidence") == "fail" and _status(steps, "metrics_recomputed_from_cited_records") == "fail"
    assert evaluator.verdict(steps)[0] == "FAIL"
    # an ineligible placement / over-cap amount / broken arithmetic fails the decision group
    over = json.loads(json.dumps(row))
    over["allocations_json"][0]["allocation_usd"] += 500
    over["unallocated_budget_usd"] -= 500
    assert _status(evaluator.evaluate_case(req, over, trace), "eligibility_caps_budget") == "fail"
    nomatch = json.loads(json.dumps(row))
    nomatch["rationale"] = "Looks good."
    assert _status(evaluator.evaluate_case(req, nomatch, trace), "rationale_cites_goal_budget_limit") == "warn"
    assert evaluator.verdict(steps, judge_score=1)[0] == "FAIL"
    assert evaluator.verdict(evaluator.evaluate_case(req, row, trace), judge_score=1)[0] == "WARN"


def test_evaluator_report_has_one_line_per_case(tmp_path):
    req, row, trace = _eval_fixture()
    results = [{"case_id": "case_01", "verdict": "PASS", "steps": evaluator.evaluate_case(req, row, trace), "judge": None}]
    out = tmp_path / "evaluation.md"
    args = Namespace(output="o.csv", input="r.csv", judge=False)
    counts = evaluator.write_report(out, results, None, args)
    text = out.read_text(encoding="utf-8")
    assert counts["PASS"] == 1 and "- `case_01` **PASS**" in text and "## Summary" in text and "\r" not in text


# ---- usage report -----------------------------------------------------------------------------------------------------

def test_usage_math_and_judge_section():
    rows = [
        {"run_id": "r", "provider": "openai", "model": "gpt-6.2-sol", "purpose": "plan", "case_id": "a",
         "input_tokens": 1000, "cached_tokens": 200, "output_tokens": 500, "cost_usd": 0.00664, "fallback_used": False},
        {"run_id": "r", "provider": "openai", "model": "gpt-6.2-sol", "purpose": "plan", "case_id": "b",
         "input_tokens": 3000, "cached_tokens": 0, "output_tokens": 1000, "fallback_used": False},      # cost derived
        {"run_id": "r", "provider": "groq", "model": "openai/gpt-oss-120b", "purpose": "plan", "case_id": "b",
         "input_tokens": 2000, "output_tokens": 400, "cost_usd": 0.0, "fallback_used": True},
        {"run_id": "r", "provider": "groq", "model": "openai/gpt-oss-120b", "purpose": "plan", "case_id": "a",
         "input_tokens": 0, "output_tokens": 0, "cache_hit": True},
        {"run_id": "r", "provider": "openai", "model": "gpt-6-luna", "purpose": "judge", "case_id": "a",
         "input_tokens": 1000, "cached_tokens": 0, "output_tokens": 100, "cost_usd": 0.00015},
    ]
    per, tot = usage_report.summarize([r for r in rows if r["purpose"] != "judge"])
    assert tot["calls"] == 3 and tot["cache_hits"] == 1 and tot["input"] == 6000 and tot["output"] == 1900
    assert tot["cached"] == 200 and tot["fallbacks"] == 1
    assert tot["cost"] == pytest.approx(0.00664 + (3000 * 2.0 + 1000 * 10.0) / 1e6)
    text = usage_report.build(rows, "r")
    assert "Requests in the run: 2" in text and "Average tokens per request: 3,950" in text
    assert "Judge usage (evaluator" in text and "Judge cost: $0.0001" in text
    assert "gpt-6-luna" in text.split("Judge usage")[1] and "gpt-6-luna" not in text.split("## Totals")[0]
    assert usage_report.load.__doc__ is None or True


# ---- packaging --------------------------------------------------------------------------------------------------------------

@NEEDS_SCRIPTS
def test_packaging_excludes_and_secret_scan(tmp_path):
    code = tmp_path / "code"
    for rel, data in {
        "main.py": "print(1)", "README.md": "# r", "requirements.txt": "x==1", ".env": "GROQ_API_KEY=abc",
        ".env.example": "GROQ_API_KEY=", ".cache/usage.jsonl": "{}", "agent/__pycache__/a.pyc": "x", "agent/a.py": "x=1",
        "evaluation/evaluation.md": "# e", "evaluation/usage_report.md": "# u", "old.zip": "z",
        "traces/case_100.json": "{}", "traces/case_01.json": "{}", "creative_cache/creatives.json": "{}",
        ".venv/lib/x.py": "x", "tests/test_x.py": "pass",
    }.items():
        p = code / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(data, encoding="utf-8")
    got = {p.relative_to(code).as_posix() for p in pkg.code_files(code, {"case_100", "case_101"})}
    assert got == {"main.py", "README.md", "requirements.txt", ".env.example", "agent/a.py", "evaluation/evaluation.md",
                   "evaluation/usage_report.md", "traces/case_100.json", "creative_cache/creatives.json", "tests/test_x.py"}
    leaky = code / "agent" / "leak.py"
    leaky.write_text('KEY = "' + "gsk_" + "A1b2C3d4E5f6G7h8I9j0K1l2" + '"', encoding="utf-8")
    assert [h[1] for h in pkg.scan_secrets([leaky])] == ["groq key"]
    pem = code / "agent" / "pem.txt"
    pem.write_text("-----BEGIN RSA " + "PRIVATE KEY-----\n" + "A" * 60, encoding="utf-8")
    assert pkg.scan_secrets([pem])
    safe = code / "agent" / "safe.txt"
    safe.write_text("keys look like gsk_ or AIza prefixes; a PRIVATE KEY header alone is prose", encoding="utf-8")
    assert pkg.scan_secrets([safe]) == []


@NEEDS_SCRIPTS
def test_zip_layout_has_evaluation_at_the_root(tmp_path):
    base = tmp_path / "stage"
    (base / "evaluation").mkdir(parents=True)
    (base / "evaluation" / "evaluation.md").write_text("# e", encoding="utf-8")
    (base / "main.py").write_text("x", encoding="utf-8")
    pkg.build_zip(tmp_path / "code.zip", sorted(f for f in base.rglob("*") if f.is_file()), base)
    import zipfile
    names = zipfile.ZipFile(tmp_path / "code.zip").namelist()
    assert "evaluation/evaluation.md" in names and "main.py" in names and not any(n.endswith(".zip") for n in names)
    assert pkg.project_trace_dir().name.endswith("hackerrank-orchestrate-december26")


# ---- phase 4 flaw fixes ---------------------------------------------------------------------------------------------------------

def test_parser_reasks_once_when_asks_for_is_empty(monkeypatch):
    seen = []

    def fake(purpose, messages, schema, case_id=None, max_tokens=1500, meta=None, chain="planner"):
        seen.append(purpose)
        return parser.ParsedQuestion(asks_for=[] if purpose == "parse_question" else ["allocation"])

    monkeypatch.setattr(llm, "complete_json", fake)
    clean, _ = parser.parse_question(tools.get_request("case_01"), "case_01", {}, quote_texts=[])
    assert seen == ["parse_question", "parse_question/reask"] and clean.asks_for == ["allocation"]
    seen.clear()
    monkeypatch.setattr(llm, "complete_json", lambda *a, **k: (seen.append("x"), parser.ParsedQuestion())[1])
    clean, _ = parser.parse_question(tools.get_request("case_01"), "case_01", {}, quote_texts=[])
    assert len(seen) == 2 and clean.asks_for == []                      # one re-ask only, then the planner declares


def _run_case_with(monkeypatch, plans, parsed):
    from tests.test_phase4 import _mock_plan_case
    seen = _mock_plan_case(monkeypatch, plans, parsed)
    trace = {}
    row = planner.plan_case("case_01", trace)
    return row, trace, seen


def test_planner_declares_asks_when_parser_found_none(monkeypatch):
    from tests.test_phase4 import _good_plan
    plan, _ = _good_plan()
    plan.asks_for = ["allocation"]
    row, trace, _ = _run_case_with(monkeypatch, [plan], parser.ParsedQuestion(asks_for=[]))
    assert trace["asks_declared_by_planner"] is True and trace["parsed"]["asks_for"] == ["allocation"]


def test_template_test_only_for_an_explicit_test_ask(monkeypatch):
    from tests.test_phase4 import _good_plan
    plan, sug = _good_plan()
    bad = plan.model_copy(deep=True)
    bad.creative_recommendations = [planner.CreativeRec(ad_variant_id=sug[0].ad_variant_id, element="copy line",
                                                        proposed_change="x")]
    # creative edit asked, no explicit test ask: no test is required (phase 11) and no template test is added
    row, trace, _ = _run_case_with(monkeypatch, [bad, bad], parser.ParsedQuestion(asks_for=["creative_edit"]))
    assert trace["template_test_used"] is False
    assert not any(v["rule"] == "required.proposed_test" for v in trace["violations_final"])
    assert not [c for c in row["comparisons_json"] if c["status"] == "proposed"]
    # an explicit test ask: the template is the last resort and the use is marked
    row, trace, _ = _run_case_with(monkeypatch, [bad, bad], parser.ParsedQuestion(asks_for=["creative_edit", "ab_test_proposal"]))
    assert trace["template_test_used"] is True and trace["violations_final"] == []
    assert [c for c in row["comparisons_json"] if c["status"] == "proposed"]


def test_cleanup_logs_every_dropped_citation(monkeypatch):
    from tests.test_phase4 import _good_plan
    plan, sug = _good_plan()
    bad = plan.model_copy(deep=True)
    bad.evidence_refs = [planner.EvidenceRef(source_id="request", detail="x"),
                         planner.EvidenceRef(source_id="delivery_722", detail="future")]
    bad.creative_recommendations = [planner.CreativeRec(ad_variant_id=sug[0].ad_variant_id, element="copy line",
                                                        proposed_change="x", source_id="evidence_1")]
    row, trace, _ = _run_case_with(monkeypatch, [bad], parser.ParsedQuestion(asks_for=["allocation"]))
    dropped = {(d["source_id"], d["where"]) for d in trace["citations_dropped"]}
    assert dropped == {("request", "evidence_refs"), ("delivery_722", "evidence_refs"),
                       ("evidence_1", "creative_recommendations")}
    assert all(d["reason"] for d in trace["citations_dropped"]) and trace["auto_cleaned"] == 3


def test_prompt_carries_the_presubmit_checklist():
    assert "Pre-submit checklist" in planner.SYSTEM and "never invent IDs" in planner.SYSTEM
    for fragment in ("decision_rule", "held_fixed", "creative_recommendations", "proposed comparison"):
        assert fragment in planner.SYSTEM


def test_evidence_refs_cover_every_reported_row():
    from tests.test_phase4 import _good_plan
    plan, sug = _good_plan()
    req = tools.get_request("case_01")
    pack = evidence.build_evidence_pack("case_01", sections=())
    ids = {r["source_id"] for r in planner.evidence_refs(req, pack, sug, plan)}
    for r in pack["metrics"]:
        assert set(r["src"]["outcomes"]) <= ids and set(r["src"]["secondary"]) <= ids
