"""Phase 6c: a case that fails after retries still gets a row (produced by the pipeline), and fatal errors still stop the run."""
import csv
import json
import sys
from argparse import Namespace
from pathlib import Path

import pytest

from agent import config, evidence, llm, manifest, planner, tools, verifier
from evaluation import check_output, usage_report
from evaluation import main as evaluator

CODE = Path(config.CODE_DIR)
sys.path.insert(0, str(CODE))
import main as cli  # noqa: E402

SAMPLE_REQUESTS = config.DATASET / "sample_marketing_requests.csv"


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(config, "TRACES_DIR", tmp_path / "traces")
    monkeypatch.setattr(config, "RUN_LOG", tmp_path / "run.log")
    monkeypatch.setattr(manifest, "MANIFEST", tmp_path / "run_manifest.json")
    monkeypatch.setenv("RUN_ID", "run-6c")
    monkeypatch.setenv("OFFLINE", "1")
    return tmp_path


def args_for(tmp_path, ids, resume=False, workers=1, finalize=False):
    return Namespace(input=str(SAMPLE_REQUESTS), output=str(tmp_path / "out.csv"), cases=",".join(ids), limit=None,
                     resume=resume, dry_run=False, workers=workers, run_id=None, finalize=finalize)


def ok_row(cid):
    return {"case_id": cid, "allocations_json": [], "unallocated_budget_usd": tools.get_request(cid)["budget_usd"],
            "decision_metrics_json": [], "creative_recommendations_json": [], "comparisons_json": [],
            "evidence_refs_json": [], "rationale": "model plan"}


def read_rows(path):
    with open(path, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        for c in ("allocations_json", "decision_metrics_json", "creative_recommendations_json", "comparisons_json",
                  "evidence_refs_json"):
            r[c] = json.loads(r[c])
    return {r["case_id"]: r for r in rows}


def read_trace(tmp_path, cid):
    return json.loads((tmp_path / "traces" / f"{cid}.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------- the degraded row itself

def test_one_failing_case_yields_one_valid_degraded_row(env, monkeypatch):
    ids = ["case_19", "case_12", "case_01"]

    def plan(cid, trace):
        if cid == "case_12":
            raise llm.LLMError("all models failed: groq:m: invalid output")
        trace["final_row"] = ok_row(cid)
        return trace["final_row"]

    monkeypatch.setattr(planner, "plan_case", plan)
    assert cli.run(ids, args_for(env, ids)) == 0                       # the run completes
    out = env / "out.csv"
    rows = read_rows(out)
    assert list(rows) == ids                                           # one row per case, input order
    assert check_output.check(out, SAMPLE_REQUESTS, partial=True)[0] == []
    d = rows["case_12"]
    req = tools.get_request("case_12")
    pack = evidence.build_evidence_pack("case_12", sections=())
    sug = planner.suggest_allocation(req, pack)
    assert d["allocations_json"] == [{"ad_variant_id": a.ad_variant_id, "scope": {"scope_id": a.scope_id},
                                      "allocation_usd": a.allocation_usd} for a in sug] and sug
    assert float(d["unallocated_budget_usd"]) == req["budget_usd"] - sum(a.allocation_usd for a in sug)
    assert [m["ad_variant_id"] for m in d["decision_metrics_json"]] == [r["ad_variant_id"] for r in pack["metrics"]]
    assert d["creative_recommendations_json"] == [] and d["comparisons_json"] == []
    ids_cited = {e["source_id"] for e in d["evidence_refs_json"]}
    assert req["case_id"] in ids_cited and evidence.known_source_ids(pack) >= ids_cited - {"case_12"} | set()
    assert all(verifier.ref_problem(req, i) is None for i in ids_cited)         # real, dated-by-as_of source ids only
    text = d["rationale"]
    assert "model step failed" in text and "LLMError" in text and "rule-based suggestion" in text
    assert "eligible" in text and req["secondary_metric"].replace("_", " ") in text and not text.startswith(("=", "+", "-", "@"))
    t = read_trace(env, "case_12")
    assert t["path"] == "degraded" and t["degraded"] is True and t["error_class"] == "LLMError" and "all models failed" in t["error"]
    assert t["final_row"]["case_id"] == "case_12" and t["violations_final"] == []
    assert read_trace(env, "case_19").get("path") != "degraded"
    log = (env / "run.log").read_text(encoding="utf-8")
    assert "case_failed case_12" in log and "degraded case_12" in log and "LLMError" in log and "run_end" in log
    assert json.loads((env / "progress_run-6c.json").read_text(encoding="utf-8"))["degraded"] == ["case_12"]
    assert json.loads((env / "run_manifest.json").read_text(encoding="utf-8"))["cases_degraded"] == 1


def test_suggestion_that_fails_verification_degrades_to_no_allocation(env, monkeypatch):
    monkeypatch.setattr(verifier, "check_allocations",
                        lambda allocs, left, ctx: [verifier.Violation("alloc.over_cap", "allocations[0]", "pretend cap breach")])
    trace = {}
    row = planner.degraded_row("case_12", "PlanError", trace)
    req = tools.get_request("case_12")
    assert row["allocations_json"] == [] and row["unallocated_budget_usd"] == req["budget_usd"]
    assert "failed verification" in row["rationale"] and "PlanError" in row["rationale"] and trace["path"] == "degraded"


@pytest.mark.parametrize("case_id", ["case_%02d" % i for i in range(1, 26)] + ["case_636", "case_637"])
def test_degraded_rows_verify_cleanly_for_every_sample_case(case_id):
    trace = {}
    row = planner.degraded_row(case_id, "LLMError", trace)
    assert trace["violations_final"] == [], trace["violations_final"]
    req = tools.get_request(case_id)
    assert abs(float(row["unallocated_budget_usd"]) - (req["budget_usd"] - sum(a["allocation_usd"] for a in row["allocations_json"]))) < 1e-9


def test_degraded_rows_pass_the_verifier_on_scored_cases():
    with open(config.DEFAULT_INPUT, encoding="utf-8", newline="") as f:
        ids = [r["case_id"] for r in csv.DictReader(f)][:60]
    for cid in ids:
        trace = {}
        planner.degraded_row(cid, "LLMError", trace)
        assert trace["violations_final"] == [], (cid, trace["violations_final"])


# ---------------------------------------------------------------- fatal errors still stop the run

@pytest.mark.parametrize("fatal", [llm.AuthError("401 bad key"), llm.SpendCapError("run spend cap reached"),
                                   llm.OfflineError("OFFLINE=1")])
def test_fatal_errors_stop_the_run_without_degrading(env, monkeypatch, fatal):
    ids = ["case_19", "case_12", "case_01", "case_30"]

    def plan(cid, trace):
        if cid == "case_12":
            raise fatal
        trace["final_row"] = ok_row(cid)
        return trace["final_row"]

    monkeypatch.setattr(planner, "plan_case", plan)
    assert cli.run(ids, args_for(env, ids)) == 2
    traces = [json.loads(p.read_text(encoding="utf-8")) for p in (env / "traces").glob("*.json")]
    assert not any(t.get("path") == "degraded" for t in traces)         # no mass degraded rows
    assert "fatal" in (env / "run.log").read_text(encoding="utf-8")


def test_run_spend_cap_is_fatal_but_the_case_cap_is_not(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(config, "USAGE_LEDGER", tmp_path / "usage.jsonl")
    monkeypatch.setattr(config, "LLM_CACHE_DIR", tmp_path / "llm")
    monkeypatch.setenv("RUN_ID", "cap-test")
    monkeypatch.setenv("OFFLINE", "0")
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    monkeypatch.setenv("PLANNER_CHAIN", "openai:gpt-6.2-sol")
    monkeypatch.setenv("RPM_OPENAI", "100000")
    monkeypatch.setenv("TPM_OPENAI", "100000000")
    llm.SPEND.reset()

    class Out(llm.BaseModel):
        ok: bool

    monkeypatch.setattr(config, "SPEND_CAP_USD", 0.0)
    with pytest.raises(llm.SpendCapError):
        llm.complete_json("t", [{"role": "user", "content": "x"}], Out, case_id="c1")
    monkeypatch.setattr(config, "SPEND_CAP_USD", 30.0)
    monkeypatch.setattr(config, "CASE_CAP_USD", 0.0)
    llm.SPEND.reset()
    with pytest.raises(llm.LLMError) as ei:
        llm.complete_json("t", [{"role": "user", "content": "x"}], Out, case_id="c1")
    assert not isinstance(ei.value, llm.SpendCapError)                  # a per-case cap degrades that case only


# ---------------------------------------------------------------- --finalize

def test_finalize_fills_gaps_without_any_model_call(env, monkeypatch):
    ids = ["case_19", "case_12", "case_01"]
    (env / "traces").mkdir()
    good = ok_row("case_19")
    good["rationale"] = "KEEP THIS MODEL PLAN"
    (env / "traces" / "case_19.json").write_text(json.dumps({"case_id": "case_19", "final_row": good, "path": "full"}), encoding="utf-8")
    (env / "traces" / "case_12.json").write_text(json.dumps({"case_id": "case_12", "error": "boom", "error_class": "LLMError"}), encoding="utf-8")

    def forbidden(*a, **k):
        raise AssertionError("a model or planner call was attempted during --finalize")

    monkeypatch.setattr(planner, "plan_case", forbidden)
    monkeypatch.setattr(llm, "complete_json", forbidden)
    monkeypatch.setattr(llm, "_chat_call", forbidden)
    out = env / "out.csv"
    code = cli.main(["--finalize", "--input", str(SAMPLE_REQUESTS), "--cases", ",".join(ids), "--output", str(out)])
    assert code == 0
    rows = read_rows(out)
    assert list(rows) == ids and rows["case_19"]["rationale"] == "KEEP THIS MODEL PLAN"
    assert "model step failed" in rows["case_12"]["rationale"] and "LLMError" in rows["case_12"]["rationale"]
    assert "not_run" in rows["case_01"]["rationale"]                      # no trace at all: the pipeline never ran it
    assert read_trace(env, "case_12")["path"] == "degraded" and read_trace(env, "case_01")["path"] == "degraded"
    assert check_output.check(out, SAMPLE_REQUESTS, partial=True)[0] == []
    # running it again changes nothing and still calls no model
    assert cli.main(["--finalize", "--input", str(SAMPLE_REQUESTS), "--cases", ",".join(ids), "--output", str(out)]) == 0


def test_resume_retries_degraded_cases_and_a_good_retry_replaces_the_row(env, monkeypatch):
    ids = ["case_19", "case_12"]
    state = {"fail": True}

    def plan(cid, trace):
        if cid == "case_12" and state["fail"]:
            raise llm.PlanError("no plan") if hasattr(llm, "PlanError") else planner.PlanError("no plan")
        trace["final_row"] = ok_row(cid)
        trace["path"] = "full"
        return trace["final_row"]

    monkeypatch.setattr(planner, "plan_case", plan)
    assert cli.run(ids, args_for(env, ids)) == 0
    assert read_trace(env, "case_12")["path"] == "degraded"
    state["fail"] = False
    assert cli.run(ids, args_for(env, ids, resume=True)) == 0
    assert read_trace(env, "case_12")["path"] == "full"
    assert read_rows(env / "out.csv")["case_12"]["rationale"] == "model plan"


# ---------------------------------------------------------------- evaluator and usage report

def test_evaluator_gives_degraded_rows_warn_with_the_reason():
    from agent import parser
    trace = {}
    row = planner.degraded_row("case_01", "LLMError", trace)
    req = tools.get_request("case_01")
    steps = evaluator.evaluate_case(req, row, trace)
    verdict, why = evaluator.verdict(steps)
    assert verdict == "WARN", [(s.name, s.status, s.detail) for s in steps if s.status != "ok"]
    degraded = [s for s in why if s.name == "degraded_row"]
    assert degraded and "LLMError" in degraded[0].detail and "rule-based" in degraded[0].detail
    assert not [s for s in steps if s.status == "fail"]


def test_usage_report_and_manifest_count_degraded(tmp_path):
    traces = tmp_path / "traces"
    traces.mkdir()
    for i, (path, rid) in enumerate([("degraded", "r1"), ("degraded", "r1"), ("full", "r1"), ("degraded", "other")]):
        (traces / f"case_{i}.json").write_text(json.dumps({"case_id": f"case_{i}", "path": path, "run_id": rid}), encoding="utf-8")
    assert usage_report.count_degraded(traces, "r1") == 2 and usage_report.count_degraded(traces, "all") == 3
    rows = [{"run_id": "r1", "provider": "groq", "model": "m", "purpose": "plan", "case_id": "a", "input_tokens": 1, "output_tokens": 1}]
    assert "Degraded rows (the model step failed, the row is the rule-based plan): 2" in usage_report.build(rows, "r1", degraded=2)
    assert "Degraded rows: not counted" in usage_report.build(rows, "r1")
    m = {"run_id": "r1"}
    manifest.finish(m, 5, 0, tmp_path / "m.json", degraded=2)
    assert json.loads((tmp_path / "m.json").read_text(encoding="utf-8"))["cases_degraded"] == 2


def test_run_log_is_never_zipped_or_committed_and_redacts_keys(env, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-proj-" + "Zq7" * 12)
    cli.log_event("case_failed", "case_01", "bad key sk-proj-" + "Zq7" * 12)
    text = (env / "run.log").read_text(encoding="utf-8")
    assert "sk-proj-" not in text and "[redacted]" in text
    sys.path.insert(0, str(CODE.parent / "scripts"))
    pkg = pytest.importorskip("package_submission")
    assert pkg.is_excluded(Path("run.log"), set())
    assert "code/run.log" in (CODE.parent / ".gitignore").read_text(encoding="utf-8")
