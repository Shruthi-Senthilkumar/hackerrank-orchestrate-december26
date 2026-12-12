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
    p = parser.ParsedQuestion(per_arm_test_cost_usd=150, min_confirmed_outcomes=9)
    clean, drops = parser.guard(p, "no numbers here", _req())
    assert clean.per_arm_test_cost_usd == 150 and clean.min_confirmed_outcomes is None and len(drops) == 1


# ---- llm cache --------------------------------------------------------------------------------------

class Out(llm.BaseModel):
    ok: bool


def test_llm_cache_hit_makes_no_call(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "LLM_CACHE_DIR", tmp_path / "llm")
    monkeypatch.setattr(config, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(config, "USAGE_LEDGER", tmp_path / "usage.jsonl")
    monkeypatch.setenv("PLANNER_CHAIN", "groq:m1")
    monkeypatch.setenv("GROQ_API_KEY", "test-groq-key")
    monkeypatch.delenv("OFFLINE", raising=False)
    llm._THROTTLES.clear()
    llm.SPEND.reset()
    calls = []

    def fake(provider, model, messages, js, max_tokens, json_mode=False):
        calls.append(model)
        return '{"ok": true}', 7, 3, 0

    monkeypatch.setattr(llm, "_chat_call", fake)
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
