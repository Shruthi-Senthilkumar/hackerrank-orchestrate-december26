"""Regression tests for the phase 6b bug hunt: each test failed before its fix."""
import json
import sys
import threading
import time
from argparse import Namespace
from pathlib import Path
from types import SimpleNamespace

import pytest

from agent import config, llm, parser, planner, tools, writer
from evaluation import viewer
from tests.test_phase4 import _good_plan

CODE = Path(config.CODE_DIR)
sys.path.insert(0, str(CODE))
import main as cli  # noqa: E402

FAKE_KEY = "sk-proj-" + "Zq7" * 12


class Out(llm.BaseModel):
    ok: bool


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(config, "USAGE_LEDGER", tmp_path / "usage.jsonl")
    monkeypatch.setattr(config, "LLM_CACHE_DIR", tmp_path / "llm")
    monkeypatch.setattr(config, "MAX_RETRIES", 2)
    monkeypatch.setenv("RUN_ID", "run-6b")
    monkeypatch.setenv("OFFLINE", "0")
    for k in ("OPENAI_API_KEY", "GROQ_API_KEY", "CEREBRAS_API_KEY", "MISTRAL_API_KEY"):
        monkeypatch.setenv(k, "test-key-value")
    for prov in ("OPENAI", "GROQ", "CEREBRAS", "MISTRAL", "GEMINI"):
        monkeypatch.setenv(f"RPM_{prov}", "100000")
        monkeypatch.setenv(f"TPM_{prov}", "100000000")
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    llm._THROTTLES.clear()
    llm.SPEND.reset()
    return tmp_path


def response(text='{"ok": true}', finish="stop", refusal=None, tin=100, tout=50, cached=0, reasoning=0):
    msg = SimpleNamespace(content=text, refusal=refusal)
    usage = SimpleNamespace(prompt_tokens=tin, completion_tokens=tout,
                            prompt_tokens_details=SimpleNamespace(cached_tokens=cached),
                            completion_tokens_details=SimpleNamespace(reasoning_tokens=reasoning))
    return SimpleNamespace(choices=[SimpleNamespace(message=msg, finish_reason=finish)], usage=usage)


def fake_client(handler):
    """handler(**kwargs) -> response or raises; records every call's kwargs on handler.calls."""
    calls = []

    def create(**kwargs):
        calls.append(kwargs)
        return handler(**kwargs)

    handler.calls = calls
    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))


def http_error(status, text="boom", name="APIStatusError"):
    err = type(name, (Exception,), {})(text)
    err.status_code = status
    return err


def ledger(tmp):
    return [json.loads(x) for x in (tmp / "usage.jsonl").read_text(encoding="utf-8").splitlines()]


# ---------------------------------------------------------------- OpenAI path

def test_openai_request_sends_only_supported_params(env, monkeypatch):
    seen = {}
    for provider, model in (("openai", "gpt-6.2-sol"), ("groq", "openai/gpt-oss-120b"), ("mistral", "some-model")):
        handler = lambda **kw: response()          # noqa: E731
        monkeypatch.setattr(llm, "_client", lambda p, h=handler: fake_client(h))
        llm._chat_call(provider, model, [{"role": "user", "content": "x"}], planner.Plan.model_json_schema(), 777)
        seen[provider] = handler.calls[0]
    o = seen["openai"]
    assert o["max_completion_tokens"] == 777 and "max_tokens" not in o and "temperature" not in o
    assert "reasoning_effort" not in o and o["response_format"]["json_schema"]["strict"] is True
    g = seen["groq"]
    assert g["max_tokens"] == 777 and "max_completion_tokens" not in g and g["reasoning_effort"] == "low"
    assert g["response_format"]["json_schema"]["strict"] is False       # strict schemas are an OpenAI feature
    assert "reasoning_effort" not in seen["mistral"]


def test_strict_schema_is_valid_for_the_schemas_we_send():
    from evaluation.main import JudgeScore

    def bad(node, path="$"):
        out = []
        if isinstance(node, dict):
            if "properties" in node:
                if node.get("additionalProperties") is not False or set(node.get("required", [])) != set(node["properties"]):
                    out.append(path)
            if "default" in node:
                out.append(path + "/default")
            for k, v in node.items():
                out += bad(v, f"{path}/{k}")
        elif isinstance(node, list):
            for i, v in enumerate(node):
                out += bad(v, f"{path}[{i}]")
        return out

    for model in (planner.Plan, parser.ParsedQuestion, JudgeScore, planner.LitePlan):
        schema = llm.strict_schema(model.model_json_schema())
        assert schema is not None and bad(schema) == [], model.__name__


def test_usage_counts_reasoning_once_and_reads_cached_tokens(env, monkeypatch):
    handler = lambda **kw: response(tin=1000, tout=500, cached=200, reasoning=300)   # noqa: E731
    monkeypatch.setattr(llm, "_client", lambda p: fake_client(handler))
    monkeypatch.setenv("PLANNER_CHAIN", "openai:gpt-6.2-sol")
    llm.complete_json("t", [{"role": "user", "content": "x"}], Out, case_id="c1")
    row = ledger(env)[-1]
    assert row["output_tokens"] == 500 and row["cached_tokens"] == 200       # reasoning is inside completion_tokens
    assert row["cost_usd"] == pytest.approx((800 * 2.0 + 200 * 0.10 + 500 * 10.0) / 1e6)


@pytest.mark.parametrize("kind", ["refusal", "length", "content_filter"])
def test_refusal_and_truncation_fall_back_without_a_repair_turn(env, monkeypatch, kind):
    models = []

    def handler(**kw):
        models.append(kw["model"])
        if kw["model"] == "gpt-6.2-sol":
            if kind == "refusal":
                return response(text=None, refusal="I cannot help", tin=300, tout=20)
            return response(text='{"ok": tru', finish=kind, tin=300, tout=900)
        return response()

    monkeypatch.setattr(llm, "_client", lambda p: fake_client(handler))
    monkeypatch.setenv("PLANNER_CHAIN", "openai:gpt-6.2-sol,groq:good")
    assert llm.complete_json("t", [{"role": "user", "content": "x"}], Out, case_id="c").ok
    assert models == ["gpt-6.2-sol", "good"]                          # no wasted repair turn on the failing model
    bad_rows = [r for r in ledger(env) if r["model"] == "gpt-6.2-sol"]
    assert bad_rows and bad_rows[0]["input_tokens"] == 300 and bad_rows[0]["cost_usd"] > 0     # the failed call is still paid for


# ---------------------------------------------------------------- retries, auth, quota

def test_auth_error_stops_instead_of_falling_back(env, monkeypatch):
    models = []

    def handler(**kw):
        models.append(kw["model"])
        raise http_error(401, "Incorrect API key provided: " + FAKE_KEY, "AuthenticationError")

    monkeypatch.setattr(llm, "_client", lambda p: fake_client(handler))
    monkeypatch.setenv("PLANNER_CHAIN", "openai:a,groq:b")
    monkeypatch.setenv("OPENAI_API_KEY", FAKE_KEY)
    with pytest.raises(llm.AuthError) as ei:
        llm.complete_json("t", [{"role": "user", "content": "x"}], Out)
    assert models == ["a"] and FAKE_KEY not in str(ei.value)


def test_insufficient_quota_is_not_retried_and_falls_back(env, monkeypatch):
    models = []

    def handler(**kw):
        models.append(kw["model"])
        if kw["model"] == "poor":
            raise http_error(429, "You exceeded your current quota (insufficient_quota)", "RateLimitError")
        return response()

    monkeypatch.setattr(llm, "_client", lambda p: fake_client(handler))
    monkeypatch.setenv("PLANNER_CHAIN", "openai:poor,groq:good")
    assert llm.complete_json("t", [{"role": "user", "content": "x"}], Out).ok
    assert models == ["poor", "good"]


def test_server_errors_and_rate_limits_retry_then_succeed(env, monkeypatch):
    n = {"calls": 0}

    def handler(**kw):
        n["calls"] += 1
        if n["calls"] == 1:
            raise http_error(429, "slow down", "RateLimitError")
        if n["calls"] == 2:
            raise http_error(503, "unavailable", "InternalServerError")
        if n["calls"] == 3:
            raise type("APITimeoutError", (Exception,), {})("timeout")
        return response()

    monkeypatch.setattr(llm, "_client", lambda p: fake_client(handler))
    monkeypatch.setattr(config, "MAX_RETRIES", 4)
    monkeypatch.setenv("PLANNER_CHAIN", "groq:m")
    assert llm.complete_json("t", [{"role": "user", "content": "x"}], Out).ok and n["calls"] == 4


def test_spend_cap_holds_under_concurrency(env, monkeypatch):
    monkeypatch.setitem(config.PRICES, "paid", (10.0, 1.0, 10.0))
    monkeypatch.setenv("PLANNER_CHAIN", "openai:paid,groq:free")
    monkeypatch.setattr(config, "SPEND_CAP_USD", 0.05)             # one call is estimated near 0.02: two fit, three do not
    monkeypatch.setattr(config, "CASE_CAP_USD", 1.0)
    paid, lock, barrier = [], threading.Lock(), threading.Barrier(8)

    def handler(**kw):
        if kw["model"] == "paid":
            with lock:
                paid.append(1)
            time.sleep(0.4)
            return response(tin=1000, tout=1000)    # costs what it reserved (~0.02), so finished calls keep using the cap
        return response(tin=10, tout=10)

    monkeypatch.setattr(llm, "_client", lambda p: fake_client(handler))
    monkeypatch.setattr(llm.time, "sleep", time.sleep)

    def work(i):
        barrier.wait()
        llm.complete_json("t", [{"role": "user", "content": f"q{i}"}], Out, case_id=f"c{i}", max_tokens=1000)

    threads = [threading.Thread(target=work, args=(i,)) for i in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert 1 <= len(paid) <= 2, f"{len(paid)} paid calls were in flight under a cap that fits two"


def test_per_case_cap_blocks_paid_models_for_that_case_only(env, monkeypatch):
    monkeypatch.setenv("PLANNER_CHAIN", "openai:gpt-6.2-sol,groq:free")
    monkeypatch.setattr(config, "CASE_CAP_USD", 0.0001)
    models = []
    monkeypatch.setattr(llm, "_client", lambda p: fake_client(lambda **kw: (models.append(kw["model"]), response())[1]))
    llm.complete_json("t", [{"role": "user", "content": "x"}], Out, case_id="c1")
    assert models == ["free"]


# ---------------------------------------------------------------- output contract

def test_json_cells_never_contain_unicode_line_separators(tmp_path):
    bad = "line" + chr(0x2028) + "sep" + chr(0x2029) + "para" + chr(0x85) + "nel"
    row = {"case_id": "case_01", "allocations_json": [], "unallocated_budget_usd": 1, "decision_metrics_json": [],
           "creative_recommendations_json": [{"element": bad}], "comparisons_json": [], "evidence_refs_json": [],
           "rationale": "ok"}
    path = tmp_path / "o.csv"
    writer.write_csv(path, [row])
    text = path.read_text(encoding="utf-8")
    assert not any(ch in text for ch in (chr(0x2028), chr(0x2029), chr(0x85)))
    assert len(text.splitlines()) == 2                                       # header + one row for any line-based reader
    assert json.loads(next(__import__("csv").reader(text.splitlines()[1:2]))[2 + 2])[0]["element"] == bad


def test_rationale_is_one_line_after_assembly():
    plan, sug = _good_plan()
    plan = plan.model_copy(update={"rationale": "First line.\n\nSecond   line\twith tabs.\r\n"})
    req = tools.get_request("case_01")
    from agent import evidence
    pack = evidence.build_evidence_pack("case_01", sections=())
    ctx = planner.build_ctx(req, parser.ParsedQuestion(asks_for=["allocation"]), pack, sug)
    row = planner.assemble(ctx, plan, sug, [])
    assert row["rationale"] == "First line. Second line with tabs."


def test_output_file_is_written_atomically(tmp_path, monkeypatch):
    path = tmp_path / "o.csv"
    good = {"case_id": "case_01", "allocations_json": [], "unallocated_budget_usd": 1, "decision_metrics_json": [],
            "creative_recommendations_json": [], "comparisons_json": [], "evidence_refs_json": [], "rationale": "ok"}
    writer.write_csv(path, [good])
    before = path.read_bytes()
    calls = {"n": 0}
    real = writer.format_row

    def flaky(row, cols):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("disk or logic failure mid-write")
        return real(row, cols)

    monkeypatch.setattr(writer, "format_row", flaky)
    with pytest.raises(RuntimeError):
        writer.write_csv(path, [dict(good, case_id="case_02"), good])
    assert path.read_bytes() == before                                       # the previous complete file is untouched
    assert not list(tmp_path.glob("*.tmp"))


def test_unallocated_has_no_negative_zero_or_float_dust():
    req = {"budget_usd": 100.0}
    allocs = [planner.Alloc(ad_variant_id="a", scope_id="s", allocation_usd=a) for a in (33.3, 33.3, 33.4)]
    assert planner.unallocated(req, allocs) == 0 and str(planner.unallocated(req, allocs)) == "0"
    assert str(planner.unallocated({"budget_usd": 0}, [])) == "0"
    assert planner.unallocated({"budget_usd": 0.3}, [planner.Alloc(ad_variant_id="a", scope_id="s", allocation_usd=0.1)]) == 0.2
    assert writer.format_row({"case_id": "c", "unallocated_budget_usd": -0.0, **{k: [] for k in writer.JSON_COLUMNS},
                              "rationale": "r"}, writer.header())[2] == 0


# ---------------------------------------------------------------- resume, crashes, checkpoints

def test_resume_keeps_the_previous_run_id(tmp_path, monkeypatch):
    from agent import manifest
    monkeypatch.setattr(manifest, "MANIFEST", tmp_path / "run_manifest.json")
    (tmp_path / "run_manifest.json").write_text(json.dumps({"run_id": "final-run"}), encoding="utf-8")
    assert cli.resolve_run_id(Namespace(resume=True, run_id=None)) == "final-run"
    assert cli.resolve_run_id(Namespace(resume=True, run_id="explicit")) == "explicit"
    assert cli.resolve_run_id(Namespace(resume=False, run_id=None)) is None
    (tmp_path / "run_manifest.json").unlink()
    assert cli.resolve_run_id(Namespace(resume=True, run_id=None)) is None


def _args(tmp_path, ids, resume=False, workers=2):
    return Namespace(input=str(config.DATASET / "sample_marketing_requests.csv"), output=str(tmp_path / "o.csv"),
                     cases=",".join(ids), limit=None, resume=resume, dry_run=False, workers=workers, run_id=None)


def test_crashed_case_is_reported_and_retried_not_skipped(env, monkeypatch, tmp_path):
    from agent import manifest
    monkeypatch.setattr(manifest, "MANIFEST", tmp_path / "run_manifest.json")
    monkeypatch.setattr(config, "TRACES_DIR", tmp_path / "traces")
    ids = ["case_01", "case_02", "case_03"]
    ok_row = lambda cid: {"case_id": cid, "allocations_json": [], "unallocated_budget_usd": 0, "decision_metrics_json": [],   # noqa: E731
                          "creative_recommendations_json": [], "comparisons_json": [], "evidence_refs_json": [], "rationale": "r"}

    def plan(cid, trace):
        if cid == "case_02":
            raise KeyError("unexpected bug for this case only")
        trace["final_row"] = ok_row(cid)
        return trace["final_row"]

    monkeypatch.setattr(planner, "plan_case", plan)
    assert cli.run(ids, _args(tmp_path, ids)) == 0                           # the crash became a degraded row, the rest finished
    t = json.loads((tmp_path / "traces" / "case_02.json").read_text(encoding="utf-8"))
    assert "KeyError" in t["error"] and t["path"] == "degraded" and t["error_class"] == "KeyError"
    ran = []
    monkeypatch.setattr(planner, "plan_case", lambda cid, trace: (ran.append(cid), plan_ok(cid, trace))[1])

    def plan_ok(cid, trace):
        trace["final_row"] = ok_row(cid)
        return trace["final_row"]

    assert cli.run(ids, _args(tmp_path, ids, resume=True)) == 0
    assert ran == ["case_02"]                                                # only the crashed case was retried


def test_auth_error_is_fatal_for_the_whole_run(env, monkeypatch, tmp_path):
    from agent import manifest
    monkeypatch.setattr(manifest, "MANIFEST", tmp_path / "run_manifest.json")
    monkeypatch.setattr(config, "TRACES_DIR", tmp_path / "traces")

    def plan(cid, trace):
        raise llm.AuthError("invalid key")

    monkeypatch.setattr(planner, "plan_case", plan)
    ids = ["case_01", "case_02", "case_03", "case_04"]
    assert cli.run(ids, _args(tmp_path, ids, workers=1)) == 2
    assert len(list((tmp_path / "traces").glob("*.json"))) <= 1               # stopped, did not grind through every case


def test_progress_and_traces_leave_no_temp_files(env, monkeypatch, tmp_path):
    from agent import manifest
    monkeypatch.setattr(manifest, "MANIFEST", tmp_path / "run_manifest.json")
    monkeypatch.setattr(config, "TRACES_DIR", tmp_path / "traces")
    monkeypatch.setattr(planner, "plan_case", lambda cid, trace: (_ for _ in ()).throw(llm.LLMError("x")))
    cli.run(["case_01"], _args(tmp_path, ["case_01"]))
    assert not list(tmp_path.rglob("*.tmp"))
    progress = json.loads((tmp_path / "progress_run-6b.json").read_text(encoding="utf-8"))
    assert progress["failed"] == [] and progress["degraded"] == ["case_01"]


# ---------------------------------------------------------------- secrets

def test_viewer_redacts_keys_that_reach_a_trace(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", FAKE_KEY)
    trace = json.loads(((config.TRACES_DIR / "case_01.json") if (config.TRACES_DIR / "case_01.json").is_file() else sorted(config.TRACES_DIR.glob("case_*.json"))[0]).read_text(encoding="utf-8"))   # code.zip ships scored traces only
    trace["error"] = "Incorrect API key " + FAKE_KEY
    trace["notes"] = ["token=" + FAKE_KEY]
    assert FAKE_KEY not in viewer.render(trace)


def test_devlog_guard_covers_all_provider_key_shapes():
    sys.path.insert(0, str(CODE.parent / "scripts"))
    devlog = pytest.importorskip("devlog")
    for secret in ("csk-" + "a1" * 15, "Bearer " + "x" * 40, "sk-proj-" + "q9" * 15):
        with pytest.raises(ValueError):
            devlog.check("note " + secret)
    devlog.check("prose about csk- prefixes and Bearer tokens is fine")


# ---------------------------------------------------------------- findings from the code review

def _req(**kw):
    base = {"case_id": "case_01", "budget_usd": 100.0, "outcome_value_usd": None, "incentive_cost_usd": None,
            "secondary_limit_pct": 7.5, "decision_deadline": "2027-01-02", "as_of": "2026-12-10"}
    base.update(kw)
    return base


def test_deadline_in_early_next_year_is_accepted_with_the_right_year():
    p = parser.ParsedQuestion(result_needed_by="2026-01-31")
    clean, drops = parser.guard(p, "Tell us whether both arms can report by January 31.", _req())
    assert clean.result_needed_by == "2027-01-31" and not drops
    # an ISO date that really is in the past (written in the text) is still rejected
    clean, drops = parser.guard(parser.ParsedQuestion(result_needed_by="2026-01-31"), "Report by 2026-01-31.", _req())
    assert clean.result_needed_by is None and any("before as_of" in d for d in drops)


def test_numbers_split_on_commas_unless_thousands():
    assert {5.0, 10.0} <= parser._numbers("Use 5,10 arms")
    assert 1250.5 in parser._numbers("$1,250.50 of media") and 1250.0 in parser._numbers("1,250 people")
    clean, drops = parser.guard(parser.ParsedQuestion(required_per_arm=10, review_days=5),
                                "Needs 5,10 per arm", _req(secondary_limit_pct=99.0))
    assert clean.required_per_arm == 10 and clean.review_days == 5 and not drops


def test_throttle_settles_the_right_event():
    th = llm.Throttle(100, 1_000_000)
    a, b = th.wait(100), th.wait(100)
    th.settle(a, 1)
    th.settle(b, 5000)
    assert sorted(t for _, t, _ in th.events) == [1, 5000]


def test_trace_notes_are_not_duplicated_by_repeated_assembly(monkeypatch):
    from tests.test_phase4 import _mock_plan_case
    plan, sug = _good_plan()
    bad = plan.model_copy(update={
        "evidence_refs": [planner.EvidenceRef(source_id="request", detail="x")],
        "comparisons": [planner.Comparison(status="proposed", arms=["a", "b"], varied=["opening"], held_fixed=["audience"],
                                           decision_rule="Switch if cost per order falls and the uninstall rate stays within the limit.")]})
    parsed = parser.ParsedQuestion(asks_for=["allocation", "ab_test_proposal"], per_arm_test_cost_usd=10)
    _mock_plan_case(monkeypatch, [bad], parsed)
    trace = {}
    planner.plan_case("case_01", trace)
    cost_notes = [n for n in trace["notes"] if n.startswith("test cost")]
    assert len(cost_notes) == 1 and len(trace["notes"]) == len(set(trace["notes"]))


def test_prompt_does_not_ask_for_ambiguous_arm_citations():
    sentence = next(s for s in planner.SYSTEM.split(chr(10)) if s.startswith("Comparisons"))
    assert "arm_" not in planner.SYSTEM.split("evidence_refs:")[1].split(chr(10))[0]
    assert "ids" in sentence.lower()


def test_auth_error_in_the_repair_turn_is_not_swallowed_by_the_fallback(monkeypatch):
    from tests.test_phase4 import _mock_plan_case
    plan, sug = _good_plan()
    bad = plan.model_copy(update={"comparisons": [planner.Comparison(status="analyzed", comparison_id="ab-test_99",
                                                                      arms=["arm_01"], finding="x")]})
    _mock_plan_case(monkeypatch, [bad], parser.ParsedQuestion(asks_for=["allocation"]))

    def repair(ctx, plan, violations, meta, chain):
        raise llm.AuthError("401")

    monkeypatch.setattr(planner, "repair", repair)
    with pytest.raises(llm.AuthError):
        planner.plan_case("case_01", {})
