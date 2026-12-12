import csv
import json

import pytest

from agent import config, evidence, llm, parser, planner, tools, writer


def _req(**kw):
    base = {"case_id": "case_x", "budget_usd": 150.0, "outcome_value_usd": None, "incentive_cost_usd": None,
            "secondary_limit_pct": 8.0, "decision_deadline": "2026-11-25", "objective": "cost_per_outcome",
            "secondary_metric": "m", "secondary_operator": "<=", "as_of": "2026-11-22"}
    base.update(kw)
    return base


# ---- parser guard ---------------------------------------------------------------------------------

def test_parser_guard_drops_invented_values():
    q = "Experiment at $25 of media per arm plus a $10 setup fee. Use ad_139 at $22 per unit; ad_7 at $30 per unit."
    p = parser.ParsedQuestion(
        per_arm_test_cost_usd=25, one_time_fees=[parser.Fee(label="setup", usd=10), parser.Fee(label="ghost", usd=99)],
        min_confirmed_outcomes=40, number_of_arms=2,
        per_ad_unit_values=[parser.UnitValue(ad_id="ad_139", usd_per_unit=22),
                            parser.UnitValue(ad_id="ad_7", usd_per_unit=31),
                            parser.UnitValue(ad_id="ad_9", usd_per_unit=22)],
        result_needed_by="2026-12-31", ads_named=["ad_139", "ad_500"], markets_named=["Northeast", "Mars"])
    clean, drops = parser.guard(p, q + " Northeast only.", _req())
    assert clean.per_arm_test_cost_usd == 25
    assert [f.usd for f in clean.one_time_fees] == [10]
    assert clean.min_confirmed_outcomes is None
    assert [(u.ad_id, u.usd_per_unit) for u in clean.per_ad_unit_values] == [("ad_139", 22)]
    assert clean.result_needed_by is None
    assert clean.ads_named == ["ad_139"] and clean.markets_named == ["Northeast"]
    assert len(drops) >= 6


def test_parser_guard_accepts_request_derived_numbers():
    p = parser.ParsedQuestion(result_needed_by="2026-11-25", per_arm_test_cost_usd=150)
    clean, drops = parser.guard(p, "no numbers here", _req())
    assert clean.result_needed_by == "2026-11-25" and clean.per_arm_test_cost_usd == 150 and not drops


# ---- llm cache --------------------------------------------------------------------------------------

class Out(llm.BaseModel):
    ok: bool


def test_llm_cache_hit_makes_no_call(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "LLM_CACHE_DIR", tmp_path / "llm")
    monkeypatch.setattr(config, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(config, "USAGE_LEDGER", tmp_path / "usage.jsonl")
    monkeypatch.setattr(config, "REASONING_MODEL", "m1")
    monkeypatch.setattr(config, "FALLBACK_MODELS", [])
    llm._THROTTLES.clear()
    calls = []

    def fake(model, messages, js, max_tokens):
        calls.append(model)
        return '{"ok": true}', 7, 3

    monkeypatch.setattr(llm, "_groq_call", fake)
    msgs = [{"role": "user", "content": "hello"}]
    meta = {}
    assert llm.complete_json("t", msgs, Out, meta=meta).ok
    meta2 = {}
    assert llm.complete_json("t", msgs, Out, meta=meta2).ok
    assert len(calls) == 1
    assert meta["calls"][0]["input_tokens"] == 7 and not meta["calls"][0]["cache_hit"]
    assert meta2["calls"][0]["cache_hit"] is True and meta2["calls"][0]["input_tokens"] == 0
    last = json.loads((tmp_path / "usage.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert last["cache_hit"] is True and last["input_tokens"] == 0 and last["output_tokens"] == 0


# ---- allocation arithmetic and clipping --------------------------------------------------------------

def _pack():
    def row(ad, sid, cap, why="scope_max_spend"):
        return {"ad_variant_id": ad, "scope": {"scope_id": sid}, "fundable_cap_usd": cap, "cap_binding": why,
                "spend_usd": 10.0, "qualifying_outcomes": 2, "primary": {"name": "cost_per_outcome", "unit": "USD",
                "value": 5.0, "status": "confirmed"}, "secondary": {"name": "m", "value": 4.0, "status": "confirmed"},
                "src": {"deliveries": [], "outcomes": [], "secondary": []}, "cap_sources": [sid]}
    return {"metrics": [row("ad_1", "scope_1", 60), row("ad_2", "scope_1", 80), row("ad_1", "scope_2", 100),
                        row("ad_3", "scope_3", 0.0, "ad_limit_max_spend")],
            "scopes": [{"scope_id": "scope_1", "eligible": True, "max_spend_usd": 90},
                       {"scope_id": "scope_2", "eligible": True, "max_spend_usd": 200},
                       {"scope_id": "scope_3", "eligible": True, "max_spend_usd": 50},
                       {"scope_id": "scope_9", "eligible": False, "max_spend_usd": 50}]}


def A(ad, sid, amt):
    return planner.Alloc(ad_variant_id=ad, scope_id=sid, allocation_usd=amt)


def test_clipping_rules():
    req = _req(budget_usd=200.0)
    allocs, notes = planner.clip_allocations(req, _pack(), [
        A("ad_1", "scope_1", 100),    # over ad cap 60
        A("ad_2", "scope_1", 70),     # scope_1 total 130 > scope cap 90
        A("ad_1", "scope_2", 90),
        A("ad_3", "scope_3", 20),     # cap 0
        A("ad_1", "scope_9", 10),     # ineligible scope
        A("ad_8", "scope_2", 10),     # no delivery evidence
        A("ad_1", "scope_2", -5)])    # merges into 85
    got = {(a.ad_variant_id, a.scope_id): a.allocation_usd for a in allocs}
    assert sum(v for (ad, s), v in got.items() if s == "scope_1") <= 90
    assert got[("ad_1", "scope_2")] == 85
    assert ("ad_3", "scope_3") not in got and ("ad_1", "scope_9") not in got and ("ad_8", "scope_2") not in got
    assert sum(got.values()) <= 200
    assert any("not eligible" in n for n in notes) and any("clipped" in n for n in notes)


def test_total_never_exceeds_budget_and_unallocated_math():
    req = _req(budget_usd=100.0)
    allocs, _ = planner.clip_allocations(req, _pack(), [A("ad_1", "scope_1", 60), A("ad_1", "scope_2", 100)])
    assert sum(a.allocation_usd for a in allocs) == 100
    assert planner.unallocated(req, allocs) == 0
    assert planner.unallocated(req, [A("ad_1", "scope_1", 33.5)]) == 66.5
    assert planner.unallocated(req, []) == 100


def test_price_tests_fills_budget_fit():
    parsed = parser.ParsedQuestion(per_arm_test_cost_usd=25, one_time_fees=[parser.Fee(label="setup", usd=10)])
    comp = planner.Comparison(status="proposed", arms=["A", "B"], varied=["x"], held_fixed=["y"])
    done = planner.Comparison(status="analyzed", comparison_id="ab-test_01", arms=["arm_01", "arm_02"])
    out, notes = planner.price_tests(parsed, [comp, done], available=60)
    assert out[0]["estimated_cost_usd"] == 60 and out[0]["available_for_test_usd"] == 60 and out[0]["fits_budget"]
    assert "estimated_cost_usd" not in out[1]
    out, _ = planner.price_tests(parsed, [comp], available=59)
    assert out[0]["fits_budget"] is False


# ---- writer ----------------------------------------------------------------------------------------

def test_writer_header_lf_and_json(tmp_path):
    row = {"case_id": "case_1", "allocations_json": [{"ad_variant_id": "ad_1", "scope": {"scope_id": "scope_1"},
                                                      "allocation_usd": 5}],
           "unallocated_budget_usd": 15.0, "decision_metrics_json": [], "creative_recommendations_json": [],
           "comparisons_json": [{"status": "proposed", "arms": ["a, b", "c\nd"], "note": "naïve — ok"}],
           "evidence_refs_json": [], "rationale": "Line one, with comma and \"quotes\"."}
    path = tmp_path / "o.csv"
    writer.write_csv(path, [row])
    raw = path.read_bytes()
    assert b"\r" not in raw
    with open(config.DATASET / "output.csv", encoding="utf-8", newline="") as f:
        expected_header = next(csv.reader(f))
    with open(path, encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f))
    assert rows[0] == expected_header and len(rows) == 2
    assert rows[1][2] == "15"
    cmp_cell = rows[1][5]
    assert "\n" not in cmp_cell.replace("\\n", "") and json.loads(cmp_cell)[0]["arms"][1] == "c\nd"
    assert json.loads(rows[1][1])[0]["allocation_usd"] == 5
    with pytest.raises(ValueError):
        writer.format_row({**row, "allocations_json": "x"}, expected_header)


# ---- tool allow-list --------------------------------------------------------------------------------

def test_toolbox_rejects_unknown_tools_and_foreign_ids():
    pack = {"ads": [{"ad": "ad_1"}], "metrics": [{"src": {"deliveries": ["delivery_1"]}}], "ab_tests": []}
    box = planner.ToolBox(_req(), pack)
    assert "unknown tool" in box.call("run_shell", {"cmd": "dir"})["error"]
    assert "invalid arguments" in box.call("get_creative", {"ad_id": "ad_1", "path": "../x"})["error"]
    assert "not part of this case" in box.call("get_creative", {"ad_id": "ad_77"})["error"]
    assert "not part of this case" in box.call("get_video_segments", {"delivery_id": "delivery_9"})["error"]
    assert "not part of this case" in box.call("get_ab_test", {"comparison_id": "ab-test_1"})["error"]
    assert sorted(box.registry) == ["get_ab_test", "get_creative", "get_peer_benchmarks", "get_video_segments"]


# ---- end to end with mocked model ---------------------------------------------------------------------

def test_plan_case_with_mocked_model(monkeypatch):
    cid = "case_01"
    pack = evidence.build_evidence_pack(cid)
    row0 = pack["metrics"][0]
    ad, sid = row0["ad_variant_id"], row0["scope"]["scope_id"]
    bogus = planner.Plan(
        allocations=[planner.Alloc(ad_variant_id=ad, scope_id=sid, allocation_usd=9999)],
        evidence_refs=[planner.EvidenceRef(source_id="outcome-report_999999", detail="invented"),
                       planner.EvidenceRef(source_id=ad, detail="the ad")],
        creative_recommendations=[planner.CreativeRec(ad_variant_id=ad, element="copy", proposed_change="x",
                                                      source_id="video-segment_999999")],
        rationale="ok")

    def fake(purpose, messages, schema, case_id=None, max_tokens=1500, meta=None):
        if schema is parser.ParsedQuestion:
            return parser.ParsedQuestion(question_type="allocation", per_arm_test_cost_usd=777)
        return planner.PlannerTurn(plan=bogus)

    monkeypatch.setattr(llm, "complete_json", fake)
    trace = {}
    row = planner.plan_case(cid, trace)
    req = tools.get_request(cid)
    alloc = row["allocations_json"][0]["allocation_usd"]
    assert alloc <= (row0["fundable_cap_usd"] or req["budget_usd"]) and alloc <= req["budget_usd"]
    assert row["unallocated_budget_usd"] == req["budget_usd"] - alloc
    ids = {r["source_id"] for r in row["evidence_refs_json"]}
    assert "outcome-report_999999" not in ids and ad in ids and cid in ids
    assert "source_id" not in row["creative_recommendations_json"][0]
    assert trace["clip_notes"] and trace["final_row"] is row
    assert any("per_arm_test_cost_usd" in d for d in trace["parser_drops"])
    assert len(row["decision_metrics_json"]) == len(pack["metrics"])
    assert row["decision_metrics_json"][0]["primary"] == row0["primary"]


def test_repour_fills_best_row_first_when_scope_cap_exceeded():
    req = _req(budget_usd=200.0)
    allocs, notes = planner.clip_allocations(req, _pack(), [A("ad_1", "scope_1", 40), A("ad_2", "scope_1", 70)])
    got = {(a.ad_variant_id, a.scope_id): a.allocation_usd for a in allocs}
    assert got == {("ad_1", "scope_1"): 60, ("ad_2", "scope_1"): 30}
    assert any("re-poured" in n for n in notes)


def test_compact_view_columns_align():
    v = evidence.compact_view(evidence.build_evidence_pack("case_01", sections=("video",)))
    assert all(len(r) == len(v["rows_cols"]) for r in v["rows"])
    assert v["ab_tests"] and all(len(a) == len(v["ab_tests"][0]["arms_cols"]) for t in v["ab_tests"] for a in t["arms"])
    assert evidence.pack_tokens(v) < evidence.pack_tokens(evidence.build_evidence_pack("case_01", sections=("video",)))


def test_suggested_allocation_matches_worked_samples():
    with open(config.DATASET / "sample_output.csv", encoding="utf-8", newline="") as f:
        ref = {r["case_id"]: r for r in csv.DictReader(f)}
    ok = 0
    for cid, r in ref.items():
        pack = evidence.build_evidence_pack(cid, sections=())
        mine = {(a.ad_variant_id, a.scope_id): a.allocation_usd
                for a in planner.suggest_allocation(tools.get_request(cid), pack)}
        want = {(a["ad_variant_id"], a["scope"]["scope_id"]): a["allocation_usd"]
                for a in json.loads(r["allocations_json"])}
        ok += mine == want
    assert ok >= 35
